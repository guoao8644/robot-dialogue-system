"""PICO VR ブリッジ（プラグイン）。

PICO 内の Unity クライアントと WebSocket 1 本で通信し、
MuJoCo シミュレーションと VR を同期させる：

  下り（サーバー → ヘッドセット）
    - 接続時: シーン情報（ワールドの geom 一覧・移動可能範囲など）
    - 30Hz:   ロボット全リンクのワールド位姿（Unity は置くだけ。関節計算は不要）
    - 随時:   ロボット音声 PCM（バイナリ 0x02 + pcm16 24kHz mono）
  上り（ヘッドセット → サーバー）
    - 20Hz 程度: ユーザー位姿 {"type":"pose","x":..,"y":..,"yaw":..}
                 （スティック移動・頭の向きは Unity 側で処理した結果を送る）
    - 随時:   マイク PCM（バイナリ 0x01 + pcm16 24kHz mono）

本体コードへの依存は「main.py が VRBridge を生成し、毎フレーム tick() を
呼ぶ」「RealtimeDialogue に audio_bridge として渡す」の 2 点だけ。
VR を使わない起動（--vr なし）では一切読み込まれない。
"""
import asyncio
import json
import queue
import threading
import time

import mujoco
import numpy as np

BROADCAST_HZ = 30
MSG_MIC = 0x01     # ヘッドセット → サーバー: マイク PCM
MSG_VOICE = 0x02   # サーバー → ヘッドセット: ロボット音声 PCM
PCM_RATE = 24000   # 双方向とも pcm16 mono 24kHz


class AudioBridge:
    """RealtimeDialogue と VR サーバーの間の音声受け渡し。

    RealtimeDialogue からは sounddevice の代わりとして使われる：
      - mic_q   : ヘッドセットのマイク PCM（上り）
      - out_q   : ロボット音声 PCM（下り、ヘッドセットで再生）
      - speaking(): ロボット音声が再生中か（エコーゲート用）
    """

    def __init__(self):
        self.mic_q = queue.Queue(maxsize=400)
        self.out_q = queue.Queue(maxsize=400)
        self._play_until = 0.0

    def feed_mic(self, pcm: bytes):
        try:
            self.mic_q.put_nowait(pcm)
        except queue.Full:
            pass

    def play(self, pcm: bytes):
        try:
            self.out_q.put_nowait(pcm)
        except queue.Full:
            return
        dur = len(pcm) / 2 / PCM_RATE
        now = time.monotonic()
        self._play_until = max(now, self._play_until) + dur

    def speaking(self) -> bool:
        return time.monotonic() < self._play_until + 0.4

    def clear(self):
        while not self.out_q.empty():
            try:
                self.out_q.get_nowait()
            except queue.Empty:
                break
        self._play_until = 0.0


class VRBridge:
    """MuJoCo と PICO クライアントの同期ブリッジ。

    スレッド構成:
      - ビューアスレッド: 毎フレーム tick() を呼ぶ（位姿のスナップショット取得と
        ユーザー位姿の反映。MuJoCo データはこのスレッドからしか触らない）
      - VR スレッド: asyncio で WebSocket サーバー（配信・受信）
    """

    def __init__(self, model, data, user_mid, port=8765):
        self.model = model
        self.data = data
        self.user_mid = int(user_mid)
        self.port = port
        self.audio = AudioBridge()

        # ロボットのボディ一覧（mocap でない可動ボディ = G1 のリンク）
        self._bodies = []
        for b in range(1, model.nbody):
            if model.body_mocapid[b] < 0:
                name = mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_BODY, b)
                self._bodies.append((b, name or f"body{b}"))

        self._scene_msg = self._build_scene_msg()
        self._lock = threading.Lock()
        self._pending_pose = None     # (x, y, yaw) ヘッドセットから
        self._robot_msg = None        # 最新のロボット位姿 JSON
        self._clients = set()
        self._loop = None
        self._thread = None

    # ── シーン情報（接続時に 1 回送る） ──
    def _build_scene_msg(self):
        m = self.model
        geoms = []
        for g in range(m.ngeom):
            if m.geom_bodyid[g] != 0:
                continue                      # ワールド静止物のみ（ロボットは別配信）
            gtype = int(m.geom_type[g])
            names = {0: "plane", 2: "sphere", 3: "capsule", 4: "ellipsoid",
                     5: "cylinder", 6: "box"}
            geoms.append({
                "name": mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_GEOM, g) or f"geom{g}",
                "type": names.get(gtype, str(gtype)),
                "pos": [round(float(v), 4) for v in m.geom_pos[g]],
                "quat": [round(float(v), 4) for v in m.geom_quat[g]],
                "size": [round(float(v), 4) for v in m.geom_size[g]],
                "rgba": [round(float(v), 3) for v in m.geom_rgba[g]],
            })
        robot = [name for _, name in self._bodies]
        return json.dumps({"type": "scene", "geoms": geoms, "robot_bodies": robot,
                           "pcm_rate": PCM_RATE}, ensure_ascii=False)

    # ── ビューアスレッドから毎フレーム ──
    def tick(self):
        # ① ヘッドセットから届いたユーザー位姿を mocap に反映
        with self._lock:
            pose = self._pending_pose
            self._pending_pose = None
        if pose is not None and self.user_mid >= 0:
            x, y, yaw = pose
            self.data.mocap_pos[self.user_mid][0] = x
            self.data.mocap_pos[self.user_mid][1] = y
            self.data.mocap_quat[self.user_mid] = [
                np.cos(yaw / 2), 0.0, 0.0, np.sin(yaw / 2)]
        # ② ロボット位姿のスナップショット
        bodies = []
        for b, name in self._bodies:
            bodies.append({
                "n": name,
                "p": [round(float(v), 4) for v in self.data.xpos[b]],
                "q": [round(float(v), 4) for v in self.data.xquat[b]],
            })
        self._robot_msg = json.dumps({"type": "robot", "bodies": bodies})

    # ── VR スレッド ──
    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True, name="vr-server")
        self._thread.start()

    def _run(self):
        asyncio.run(self._serve())

    async def _serve(self):
        import websockets

        self._loop = asyncio.get_running_loop()
        async with websockets.serve(self._handler, "0.0.0.0", self.port,
                                    max_size=2 ** 22):
            print(f"[vr] WebSocket サーバー起動 ws://0.0.0.0:{self.port}")
            await asyncio.gather(self._broadcaster(), self._voice_sender())

    async def _handler(self, ws):
        peer = getattr(ws, "remote_address", "?")
        print(f"[vr] クライアント接続: {peer}")
        self._clients.add(ws)
        try:
            await ws.send(self._scene_msg)
            async for msg in ws:
                if isinstance(msg, bytes):
                    if msg[:1] == bytes([MSG_MIC]):
                        self.audio.feed_mic(msg[1:])
                    continue
                try:
                    ev = json.loads(msg)
                except json.JSONDecodeError:
                    continue
                if ev.get("type") == "pose":
                    with self._lock:
                        self._pending_pose = (
                            float(ev.get("x", 0.0)),
                            float(ev.get("y", 0.0)),
                            float(ev.get("yaw", 0.0)),
                        )
        except Exception:
            pass
        finally:
            self._clients.discard(ws)
            print(f"[vr] クライアント切断: {peer}")

    async def _broadcast(self, msg):
        for ws in list(self._clients):
            try:
                await ws.send(msg)
            except Exception:
                self._clients.discard(ws)

    async def _broadcaster(self):
        while True:
            if self._robot_msg and self._clients:
                await self._broadcast(self._robot_msg)
            await asyncio.sleep(1.0 / BROADCAST_HZ)

    async def _voice_sender(self):
        header = bytes([MSG_VOICE])
        while True:
            try:
                pcm = self.audio.out_q.get_nowait()
            except queue.Empty:
                await asyncio.sleep(0.01)
                continue
            if self._clients:
                await self._broadcast(header + pcm)
