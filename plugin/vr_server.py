"""PICO VR ブリッジ（プラグイン）。

PICO 内の Unity クライアント（plugin/PicoStoreClient）と UDP 1 ソケットで通信する。
プロトコルは aquarium-vr-guide の実績ある方式を踏襲:

  クライアント → サーバー
    - JSON VrInput: {"device":..,"head":{"pos":[mj x,y,z],"yaw":rad},..}  約60Hz
      （クライアントは発見中ブロードキャストで送る → 本サーバーが応答すると自動発見）
    - バイナリ 0xA1: マイク PCM [0xA1][srcLen][src][seq u16][n u16][int16 @22050]

  サーバー → クライアント（既知の各クライアントへユニキャスト）
    - JSON WorldState: {"t":..,"bodies":[{"n":"g1_<link>","p":[x,y,z],
      "q":[w,x,y,z]}],"clients":[],"you":"user"}  50Hz
      q は **qpos0 の rest 姿勢からの世界回転デルタ**（g1.glb は qpos0 で
      焼かれているため。クライアントは bind 回転に積むだけ）
    - バイナリ 0xA1: ロボット音声 PCM（src="robot"、512 サンプル/フレーム @22050）

本体コードへの接続点は「main.py が tick() を毎フレーム呼ぶ」
「RealtimeDialogue に audio_bridge として渡す」の 2 点だけ（従来どおり）。
音声は GPT 側 24kHz ↔ 線形補間リサンプル ↔ ワイヤ 22050Hz。
"""
import collections
import json
import os
import queue
import socket
import struct
import threading
import time

import mujoco
import numpy as np

PORT_DEFAULT = 9101
STATE_HZ = 50
WIRE_SR = 22050        # クライアント（MicStreamer/VoiceStreamer）のレート
GPT_SR = 24000         # GPT-Realtime のレート
FRAME = 512            # 音声フレームのサンプル数（<MTU）
MAGIC = 0xA1
CLIENT_TIMEOUT = 3.0
MIC_GAIN = float(os.environ.get("VR_MIC_GAIN", "2.5"))   # PICO マイクは電平低めなので増幅
# ノイズゲート（ゲイン適用後の int16 RMS。0 で無効）。無音を GPT に流すと
# Whisper が「Bye」「Thank you」等を幻聴するため、発話時だけ通す
# 0 でゲート無効。既定は「適応モード」: 直近の暗騒音レベルを推定し、その
# 数倍を超えたら開く（マイク電平が機種で大きく違うため固定閾値は危険）
MIC_GATE = float(os.environ.get("VR_MIC_GATE", "0"))    # >0 で固定閾値（デバッグ用）
GATE_RATIO = float(os.environ.get("VR_MIC_RATIO", "2.5"))  # 暗騒音の何倍で開くか
GATE_FLOOR = float(os.environ.get("VR_MIC_FLOOR", "30"))   # 絶対下限（低め = 取りこぼさない側に倒す）
GATE_OPEN_FRAMES = 2     # 連続これだけ超えたら開く（~46ms、ノイズスパイク除け）
# 発話が終わっても 3 秒は送り続ける。GPT のサーバー VAD は「700ms の無音」を
# 検出して発話終了を判定するため、無音をカットすると永遠に応答が返らない。
# （無人時の幻聴対策は「ヘッドセットを外すとマイク停止」が主役）
GATE_HANG_FRAMES = 130   # 43fps × 3s
# 統計行の表示間隔（秒）。既定 0 = 表示しない。ターミナルは会話の字幕
# （👤 ユーザー / 🤖 ジーワン）を読むための場所なので、定期ログで埋めない。
# 通信を調べたいときだけ VR_STATS=5 のように指定する。異常（接続中なのに
# マイクが 1 フレームも届かない）は設定に関わらず警告として出る。
STATS_EVERY = float(os.environ.get("VR_STATS", "0"))
# VR 中でもロボットの声を PC のスピーカーから出す（授業・実演で周りにも
# 聞かせたいとき）。ヘッドセット側の音はそのまま鳴る。
SPEAKER = os.environ.get("VR_SPEAKER", "").strip().lower() in ("1", "true", "on")
SPEAKER_DEVICE = os.environ.get("VR_SPEAKER_DEVICE", "").strip()   # 番号か名前の一部
# 同じ姿勢を送り直さない猶予（秒）。ビューアの生成レートが 50Hz を下回ると
# 重複パケットになるため、更新が無ければこの間隔の保活だけ送る。
KEEPALIVE = 0.2


def _resample(pcm: np.ndarray, sr_from: int, sr_to: int) -> np.ndarray:
    """int16 mono の線形補間リサンプル。"""
    if sr_from == sr_to or len(pcm) == 0:
        return pcm
    n_out = int(round(len(pcm) * sr_to / sr_from))
    x_out = np.linspace(0.0, len(pcm) - 1, n_out)
    return np.interp(x_out, np.arange(len(pcm)), pcm.astype(np.float32)).astype(np.int16)


def _quat_mul_batch(A, B):
    """(N,4) x (N,4) のクォータニオン積（wxyz）をまとめて計算。"""
    w0, x0, y0, z0 = A[:, 0], A[:, 1], A[:, 2], A[:, 3]
    w1, x1, y1, z1 = B[:, 0], B[:, 1], B[:, 2], B[:, 3]
    return np.column_stack([
        w0 * w1 - x0 * x1 - y0 * y1 - z0 * z1,
        w0 * x1 + x0 * w1 + y0 * z1 - z0 * y1,
        w0 * y1 - x0 * z1 + y0 * w1 + z0 * x1,
        w0 * z1 + x0 * y1 - y0 * x1 + z0 * w1,
    ])


def _quat_mul(a, b):
    w0, x0, y0, z0 = a
    w1, x1, y1, z1 = b
    return np.array([
        w0 * w1 - x0 * x1 - y0 * y1 - z0 * z1,
        w0 * x1 + x0 * w1 + y0 * z1 - z0 * y1,
        w0 * y1 - x0 * z1 + y0 * w1 + z0 * x1,
        w0 * z1 + x0 * y1 - y0 * x1 + z0 * w1,
    ])


class _LocalSpeaker:
    """ロボットの声を PC のスピーカーにも出す（VR_SPEAKER=1）。

    通常の VR モードでは声はヘッドセットからしか聞こえない。授業や実演で
    周りの人にも聞かせたいときにこちらを有効にする。ヘッドセットへの配信とは
    独立していて、こちらが失敗しても VR 側の音は止まらない。
    """

    def __init__(self, device=None):
        import sounddevice as sd
        if isinstance(device, str) and device.strip().isdigit():
            device = int(device)
        self._q = queue.Queue(maxsize=200)
        self._sr = GPT_SR
        try:
            self._stream = sd.RawOutputStream(
                samplerate=GPT_SR, channels=1, dtype="int16", device=device)
        except Exception:
            # HDMI や一部の外部スピーカーは 24kHz を受け付けない（48kHz 固定など）。
            # デバイスの既定レートで開き直し、こちら側でリサンプルして流す
            info = sd.query_devices(device, "output")
            self._sr = int(info["default_samplerate"])
            self._stream = sd.RawOutputStream(
                samplerate=self._sr, channels=1, dtype="int16", device=device)
        self._stream.start()
        name = sd.query_devices(self._stream.device)["name"]
        rate = "" if self._sr == GPT_SR else f"（{self._sr}Hz に変換して出力）"
        print(f"[vr] ロボットの声を PC でも再生します: {name}{rate}")
        threading.Thread(target=self._loop, daemon=True).start()

    def play(self, pcm: bytes):
        try:
            self._q.put_nowait(pcm)
        except queue.Full:
            pass

    def clear(self):
        # barge-in: 再生待ちを捨てる（言いかけを引きずらない）
        while not self._q.empty():
            try:
                self._q.get_nowait()
            except queue.Empty:
                break

    def _loop(self):
        while True:
            pcm = self._q.get()
            try:
                if self._sr != GPT_SR:
                    pcm = _resample(np.frombuffer(pcm, dtype="<i2"),
                                    GPT_SR, self._sr).tobytes()
                self._stream.write(pcm)
            except Exception:
                pass


class AudioBridge:
    """RealtimeDialogue と VR サーバーの間の音声受け渡し（24kHz PCM16）。

    - mic_q   : ヘッドセットのマイク PCM（上り、24kHz に変換済み）
    - out_q   : ロボット音声 PCM（下り、24kHz のまま入れる）
    - speaking(): ロボット音声が再生中か（エコーゲート用）
    """

    def __init__(self):
        self.mic_q = queue.Queue(maxsize=400)
        self.out_q = queue.Queue(maxsize=400)
        self._play_until = 0.0
        self.clear_gen = 0          # barge-in のたびに増える（送信側がバッファを破棄する合図）
        self.speaker = None
        if SPEAKER:
            try:
                self.speaker = _LocalSpeaker(SPEAKER_DEVICE or None)
            except Exception as e:
                print(f"[vr] PC 側の再生を開始できません（VR の音声は影響なし）: {e}")
                try:    # どれを指定すればよいか分かるように候補を出す
                    import sounddevice as sd
                    outs = [f"    {i}: {d['name']}"
                            for i, d in enumerate(sd.query_devices())
                            if d["max_output_channels"] > 0]
                    print("[vr] VR_SPEAKER_DEVICE に指定できる出力先:")
                    print("\n".join(outs))
                except Exception:
                    pass

    def feed_mic(self, pcm: bytes):
        try:
            self.mic_q.put_nowait(pcm)
        except queue.Full:
            pass

    def play(self, pcm: bytes):
        if self.speaker is not None:
            self.speaker.play(pcm)
        try:
            self.out_q.put_nowait(pcm)
        except queue.Full:
            return
        dur = len(pcm) / 2 / GPT_SR
        now = time.monotonic()
        self._play_until = max(now, self._play_until) + dur

    def speaking(self) -> bool:
        return time.monotonic() < self._play_until + 0.4

    def clear(self):
        if self.speaker is not None:
            self.speaker.clear()
        while not self.out_q.empty():
            try:
                self.out_q.get_nowait()
            except queue.Empty:
                break
        self._play_until = 0.0
        self.clear_gen += 1


class VRBridge:
    """MuJoCo と PICO クライアントの UDP 同期ブリッジ。"""

    def __init__(self, model, data, user_mid, port=PORT_DEFAULT):
        self.model = model
        self.data = data
        self.user_mid = int(user_mid)
        self.port = int(port)
        self.audio = AudioBridge()

        # ロボットのボディ（mocap でない可動ボディ = G1 リンク）。名前は g1_<link>
        self._bodies = []
        for b in range(1, model.nbody):
            if model.body_mocapid[b] < 0:
                name = mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_BODY, b)
                self._bodies.append((b, "g1_" + (name or f"body{b}")))

        # rest 世界回転を qpos0 で捕獲（g1.glb は qpos0 で焼かれている。
        # keyframe で捕ると肘・膝の分だけロボットが歪む）
        scratch = mujoco.MjData(model)
        mujoco.mj_resetData(model, scratch)
        mujoco.mj_forward(model, scratch)
        self._bids = np.array([b for b, _ in self._bodies], dtype=np.int32)
        self._bnames = [n for _, n in self._bodies]
        qr = scratch.xquat[self._bids].copy()          # (N,4) rest 姿勢
        self._qrest_conj = np.column_stack([qr[:, 0], -qr[:, 1], -qr[:, 2], -qr[:, 3]])

        # 手マーカー（mocap）: シーンに存在する場合のみ追従させる
        self._hand_mids = {}
        for side, bname in (("l", "user_lhand"), ("r", "user_rhand")):
            bid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, bname)
            if bid >= 0 and model.body_mocapid[bid] >= 0:
                self._hand_mids[side] = int(model.body_mocapid[bid])
        self._lock = threading.Lock()
        self._pending_pose = None       # (x, y, yaw) mj 座標
        self._pending_hands = {}        # {"l": (x,y,z), "r": (x,y,z)}
        self._hand_seen = {"l": 0.0, "r": 0.0}   # 最終受信時刻
        self._last_user = None          # 直近の (x, y, yaw)
        self._snapshot = None           # (positions, quat deltas) — 送信スレッドが JSON 化
        self._snap_ver = 0              # 更新のたびに +1（同じ姿勢の再送を避ける）
        self._owner = None              # user mocap を動かせるクライアント（1 台だけ）
        self._clients = {}              # addr -> last_seen
        self._t0 = time.monotonic()
        self._voice_seq = 0
        self._voice_buf24 = np.zeros(0, dtype=np.int16)   # 24k 側の残り
        self._voice_buf22 = np.zeros(0, dtype=np.int16)   # 22.05k 側の未送信分
        self._sock = None
        self._threads = []
        self._mic_frames = 0
        self._mic_fwd = 0
        self._voice_frames = 0
        self._last_stat = time.monotonic()
        self._gate_open = False
        self._gate_above = 0
        self._gate_hang = 0
        self._gate_prebuf = []    # 開門時に遡って流す直前フレーム
        # 対話（GPT）の接続状態。RealtimeDialogue から set_status() で通知される
        # （マイクが届いていても GPT 未接続なら喋らないので統計行に必ず出す）
        self._status = "未接続" 
        self._rms_hist = collections.deque(maxlen=130)   # 直近 3 秒の RMS（暗騒音推定）
        self._rms_peak = 0.0
        self._rms_med = 0.0
        self._gate_thresh = 0.0
        self._state_seq = 0       # WorldState 連番（クライアントがロス検出に使う）
        self._last_ack = 0        # 最後に受け取った VrInput.seq（往復遅延の計測用）
        self._tick_count = 0      # tick() 呼び出し回数（= シミュレーション更新レート）
        self._state_sent = 0

    def set_status(self, text):
        """対話側から接続状態を通知してもらう（統計行に出す）。"""
        self._status = text

    # ── ビューアスレッドから毎フレーム ──
    def tick(self):
        with self._lock:
            pose = self._pending_pose
            self._pending_pose = None
        if pose is not None and self.user_mid >= 0:
            x, y, yaw = pose
            self.data.mocap_pos[self.user_mid][0] = x
            self.data.mocap_pos[self.user_mid][1] = y
            self.data.mocap_quat[self.user_mid] = [
                np.cos(yaw / 2), 0.0, 0.0, np.sin(yaw / 2)]
            self._last_user = (x, y, yaw)
        with self._lock:
            hands = dict(self._pending_hands)
            self._pending_hands.clear()
            seen = dict(self._hand_seen)
        now = time.monotonic()
        for side in ("l", "r"):
            mid = self._hand_mids.get(side)
            if mid is None:
                continue
            if side in hands:
                hx, hy, hz, hq = hands[side]
                self.data.mocap_pos[mid] = [hx, hy, min(2.2, max(0.1, hz))]
                n = float(np.linalg.norm(hq))
                if n > 1e-6:
                    self.data.mocap_quat[mid] = [v / n for v in hq]
            elif now - seen[side] > 0.5 and self._last_user is not None:
                # コントローラー未トラッキング: ユーザーの脇に追従させる
                ux, uy, uyaw = self._last_user
                f = (np.cos(uyaw), np.sin(uyaw))
                lat = 0.25 if side == "l" else -0.25   # 左手は進行方向の左側
                self.data.mocap_pos[mid] = [
                    ux - f[1] * lat + f[0] * 0.1,
                    uy + f[0] * lat + f[1] * 0.1,
                    0.9]
                # 未トラッキング時はユーザーの向きに合わせて構える
                self.data.mocap_quat[mid] = [np.cos(uyaw / 2 - np.pi / 4), 0.0, 0.0,
                                             np.sin(uyaw / 2 - np.pi / 4)]
        # 姿勢は numpy でまとめて計算するだけ（JSON 化は送信スレッドが行う）。
        # ビューアスレッドで json.dumps すると GIL を長く握り、送信レートが
        # 50Hz → 41Hz まで落ちていた
        p_all = self.data.xpos[self._bids]
        q_all = self.data.xquat[self._bids]
        dq = _quat_mul_batch(q_all, self._qrest_conj)
        self._snapshot = (np.round(p_all, 4).tolist(), np.round(dq, 4).tolist())
        self._snap_ver += 1
        self._tick_count += 1

    # ── サーバー ──
    def start(self):
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("0.0.0.0", self.port))
        for fn in (self._rx_loop, self._state_loop, self._voice_loop):
            th = threading.Thread(target=fn, daemon=True, name=f"vr-{fn.__name__}")
            th.start()
            self._threads.append(th)
        print(f"[vr] UDP サーバー起動 0.0.0.0:{self.port}（クライアントは自動発見）")

    def _alive_clients(self):
        now = time.monotonic()
        with self._lock:
            dead = [a for a, ts in self._clients.items() if now - ts > CLIENT_TIMEOUT]
            for a in dead:
                del self._clients[a]
                print(f"[vr] クライアント切断: {a[0]}:{a[1]}")
            return list(self._clients.keys())

    def _rx_loop(self):
        while True:
            try:
                data, addr = self._sock.recvfrom(65536)
            except OSError:
                return
            now = time.monotonic()
            with self._lock:
                if addr not in self._clients:
                    print(f"[vr] クライアント接続: {addr[0]}:{addr[1]}")
                self._clients[addr] = now
                # 操作権は 1 台だけ。複数のクライアント（別アプリや再起動で
                # ポートが変わった旧ソケット）が同じ user mocap を奪い合うと、
                # 頭部姿勢が 50Hz で交互に上書きされて画面が激しくちらつく。
                # 先に来た方を保持し、無音が続いたときだけ次へ譲る。
                if self._owner is None or now - self._clients.get(self._owner, 0) > CLIENT_TIMEOUT:
                    if self._owner != addr:
                        print(f"[vr] 操作クライアント: {addr[0]}:{addr[1]}")
                    self._owner = addr
                is_owner = (addr == self._owner)
            if not data:
                continue
            if not is_owner:
                # 見学のみ。姿勢・音声は反映しない（状態配信は受け取れる）
                continue
            if data[0] == MAGIC:
                self._on_mic(data)
                continue
            try:
                ev = json.loads(data.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            seq = ev.get("seq")
            if seq:
                self._last_ack = int(seq)
            head = ev.get("head") or {}
            pos = head.get("pos")
            if pos and len(pos) >= 2:
                with self._lock:
                    self._pending_pose = (
                        float(pos[0]), float(pos[1]), float(head.get("yaw", 0.0)))
            for side in ("l", "r"):
                hand = ev.get("left" if side == "l" else "right") or {}
                hpos = hand.get("pos")
                if hand.get("ok") and hpos and len(hpos) >= 3:
                    hrot = hand.get("rot")
                    quat = ([float(v) for v in hrot] if hrot and len(hrot) == 4
                            else [1.0, 0.0, 0.0, 0.0])
                    with self._lock:
                        self._pending_hands[side] = (
                            float(hpos[0]), float(hpos[1]), float(hpos[2]), quat)
                        self._hand_seen[side] = time.monotonic()

    def _on_mic(self, d: bytes):
        # [0xA1][srcLen][src][seq u16][n u16][pcm16 @22050]
        if len(d) < 6:
            return
        sl = d[1]
        off = 2 + sl
        if len(d) < off + 4:
            return
        n = d[off + 2] | (d[off + 3] << 8)
        off += 4
        if n <= 0 or len(d) < off + n * 2:
            return
        pcm22 = np.frombuffer(d, dtype="<i2", count=n, offset=off).astype(np.float32)
        if MIC_GAIN != 1.0:
            pcm22 = np.clip(pcm22 * MIC_GAIN, -32768, 32767)
        self._mic_frames += 1
        rms = float(np.sqrt(np.mean(pcm22 * pcm22)))
        self._rms_hist.append(rms)
        self._rms_peak = max(self._rms_peak, rms)
        # 適応閾値: 暗騒音（下位 25%）の GATE_RATIO 倍。固定値指定時はそれを使う
        if MIC_GATE > 0:
            thresh = MIC_GATE
        elif len(self._rms_hist) >= 20:
            floor = float(np.percentile(self._rms_hist, 25))
            thresh = max(floor * GATE_RATIO, GATE_FLOOR)
        else:
            thresh = 0.0            # 起動直後は素通し（取りこぼさない）
        self._gate_thresh = thresh
        if thresh > 0:
            if rms >= thresh:
                self._gate_above += 1
                if self._gate_above >= GATE_OPEN_FRAMES and not self._gate_open:
                    self._gate_open = True
                    for old in self._gate_prebuf:      # 直前の音を遡って送る（語頭を守る）
                        self.audio.feed_mic(old)
                        self._mic_fwd += 1
                    self._gate_prebuf = []
                if self._gate_open:
                    self._gate_hang = GATE_HANG_FRAMES
            else:
                self._gate_above = 0
                if self._gate_hang > 0:
                    self._gate_hang -= 1
                else:
                    self._gate_open = False
            if not self._gate_open:
                pre = _resample(pcm22.astype(np.int16), WIRE_SR, GPT_SR).tobytes()
                self._gate_prebuf.append(pre)
                if len(self._gate_prebuf) > GATE_OPEN_FRAMES + 1:
                    self._gate_prebuf.pop(0)
                return
        pcm24 = _resample(pcm22.astype(np.int16), WIRE_SR, GPT_SR)
        self.audio.feed_mic(pcm24.tobytes())
        self._mic_fwd += 1

    def _state_loop(self):
        # 締切ベース + sleep 誤差の自動補正。macOS の time.sleep(20ms) は実測
        # 24ms 眠るため（固定 4ms 超過）、そのままでは 50Hz が 41Hz に落ちる。
        # 超過分を EMA で学習して要求時間から差し引く（CPU 空転なしで 50Hz 達成）
        period = 1.0 / STATE_HZ
        next_send = time.monotonic()
        sleep_bias = 0.0
        sent_ver = -1
        last_sent = 0.0
        while True:
            snap = self._snapshot
            clients = self._alive_clients()
            # 姿勢が更新されていなければ送らない（ビューアが 27Hz なら 50Hz 送信の
            # 半分近くが同一内容の重複だった）。無通信と区別できるよう保活だけ残す。
            fresh = self._snap_ver != sent_ver
            if not fresh and time.monotonic() - last_sent < KEEPALIVE:
                clients = []
            if snap is not None and clients:
                sent_ver = self._snap_ver
                last_sent = time.monotonic()
                pos, quat = snap
                self._state_seq += 1        # 送信ごとの連番 = クライアントのロス検出が正確になる
                msg = json.dumps({
                    "t": round(time.monotonic() - self._t0, 3),
                    "n": self._state_seq, "ack": self._last_ack,
                    "bodies": [{"n": nm, "p": p, "q": q}
                               for nm, p, q in zip(self._bnames, pos, quat)],
                    "clients": [], "you": "user"}).encode()
                for addr in clients:
                    try:
                        self._sock.sendto(msg, addr)
                        self._state_sent += 1
                    except OSError:
                        pass
            now = time.monotonic()
            if now - self._last_stat > max(5.0, STATS_EVERY):
                span = now - self._last_stat
                if self._clients and STATS_EVERY > 0:
                    lvl = (f"RMS中央{np.median(self._rms_hist):.0f}/ピーク{self._rms_peak:.0f}"
                           f"/閾値{self._gate_thresh:.0f}" if self._rms_hist else "RMS n/a")
                    gpt = " | GPT " + self._status
                    print(f"[vr] {span:.0f}s: 物体更新 {self._tick_count / span:.1f}Hz生成 / "
                          f"{self._state_sent / span:.1f}Hz送信 | "
                          f"mic 受信{self._mic_frames}/通過{self._mic_fwd} {lvl} / "
                          f"robot声 {self._voice_frames}f{gpt}")
                # マイクが来ないのは「まだヘッドセットを被っていない」だけのことが
                # 多く、警告を出すと会話の字幕を邪魔する。通信を見たいときは
                # VR_STATS=5 を付ける
                self._rms_peak = 0.0
                self._mic_frames = self._mic_fwd = self._voice_frames = 0
                self._tick_count = self._state_sent = 0
                self._last_stat = now
            next_send += period
            delay = next_send - time.monotonic()
            if delay > 0:
                req = max(0.0, delay - sleep_bias)
                t_sleep = time.monotonic()
                time.sleep(req)
                over = (time.monotonic() - t_sleep) - req
                sleep_bias = min(period * 0.5, 0.9 * sleep_bias + 0.1 * max(0.0, over))
            else:
                next_send = time.monotonic()      # 大幅に遅れたら位相を取り直す

    def _voice_loop(self):
        # GPT は音声を実時間よりずっと速く生成する。そのまま送るとクライアントの
        # 3 秒リングバッファが溢れて先頭が捨てられ、「速く聞こえる・途切れる」
        # 症状になる。ここで実時間ペース（わずかに速い 1.1x 上限）に絞って送る。
        src = b"robot"
        header_base = bytes([MAGIC, len(src)]) + src
        frame_dur = FRAME / WIRE_SR / 1.1     # ≈21ms/フレーム（1.1x で遅延を回収）
        next_send = time.monotonic()
        gen = self.audio.clear_gen
        while True:
            if gen != self.audio.clear_gen:   # barge-in: 未送信の音声を破棄
                gen = self.audio.clear_gen
                self._voice_buf24 = np.zeros(0, dtype=np.int16)
                self._voice_buf22 = np.zeros(0, dtype=np.int16)
                next_send = time.monotonic()
            try:
                pcm = self.audio.out_q.get(timeout=0.02)
            except queue.Empty:
                pcm = None
            if pcm:
                self._voice_buf24 = np.concatenate(
                    [self._voice_buf24, np.frombuffer(pcm, dtype="<i2")])
            # 24k → 22.05k へまとめてリサンプル（境界ノイズを避けるためブロック処理）
            if len(self._voice_buf24) >= 2400:
                block = self._voice_buf24
                self._voice_buf24 = np.zeros(0, dtype=np.int16)
                self._voice_buf22 = np.concatenate(
                    [self._voice_buf22, _resample(block, GPT_SR, WIRE_SR)])
            # 実時間ペースで 512 サンプルずつ送信
            now = time.monotonic()
            while len(self._voice_buf22) >= FRAME and now >= next_send:
                frame, self._voice_buf22 = self._voice_buf22[:FRAME], self._voice_buf22[FRAME:]
                pkt = (header_base
                       + struct.pack("<HH", self._voice_seq & 0xFFFF, FRAME)
                       + frame.tobytes())
                self._voice_seq = (self._voice_seq + 1) & 0xFFFF
                self._voice_frames += 1
                for addr in self._alive_clients():
                    try:
                        self._sock.sendto(pkt, addr)
                    except OSError:
                        pass
                next_send = max(next_send + frame_dur, now - 0.2)
                now = time.monotonic()
