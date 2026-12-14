#!/usr/bin/env python3
"""G1 ロボット音声対話システム — MuJoCo シミュレータ + GPT-Realtime 音声制御。

起動方法:
  macOS:    mjpython main.py     （Mac の MuJoCo ビューアは mjpython が必須）
  Windows:  python main.py

モード:
  デフォルト  OpenAI Realtime API による音声対話（OPENAI_API_KEY とマイクが必要）
  --text      テキストコマンドモード（API キー不要。デモ・デバッグ用）

言語（lang.py）:
  既定は英語。settings.txt の ROBOT_LANG=ja または --lang ja で日本語になる。
  プロンプトは英語が prompt_en.txt、日本語が prompt.txt。

シーン:
  scenes/<シーン名>/ に scene.xml と config.py（位置プリセット・グリッド）を置き、
  settings.txt の SCENE=<シーン名> で切り替える。プロンプトはトップレベルの
  prompt_en.txt（英語）/ prompt.txt（日本語）。
  モーション（motions/）とロボットモデル（scenes/g1/）は全シーン共通。

ウィンドウ内の操作:
  Z キー      視点の切り替え（フリー → ロボット視点 → お客様視点 → ...）
  矢印キー    人間モデルの移動（↑↓ = 前進/後退, ←→ = 旋回）
"""
import argparse
import asyncio
import importlib.util
import math
import os
import sys
import threading
import time

import mujoco
import numpy as np

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

import lang
from lang import tr
from robot_sim import RobotController
from robot_sim.presets import motion_descriptions

SCENES_DIR = os.path.join(BASE_DIR, "scenes")
MOTION_DIR = os.path.join(BASE_DIR, "motions")
SIM_FPS = 30.0      # 描画の上限 FPS（低スペック機での負荷を抑える）


def load_env_file(path=os.path.join(BASE_DIR, "settings.txt")):
    """プロジェクト直下の settings.txt を読み込む（既存の環境変数が優先）。

    形式: KEY=VALUE（# 始まりはコメント）。settings.txt は .gitignore 済み
    なので API キーを安全に置ける。
    """
    if not os.path.exists(path):
        return
    from textfile import read_text

    for line in read_text(path).splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def available_scenes():
    return sorted(
        d for d in os.listdir(SCENES_DIR)
        if os.path.exists(os.path.join(SCENES_DIR, d, "scene.xml")))


def load_scene(name):
    """scenes/<name>/ から scene.xml のパスと config モジュールを返す。"""
    scene_dir = os.path.join(SCENES_DIR, name)
    xml = os.path.join(scene_dir, "scene.xml")
    cfg_path = os.path.join(scene_dir, "config.py")
    if not (os.path.exists(xml) and os.path.exists(cfg_path)):
        print(tr(f"⚠️  シーン '{name}' が見つかりません（scenes/{name}/scene.xml + config.py が必要）",
                 f"⚠️  Scene '{name}' not found (it needs scenes/{name}/scene.xml + config.py)"))
        print(tr("   利用可能なシーン: ", "   Available scenes: ") + ", ".join(available_scenes()))
        sys.exit(1)
    spec = importlib.util.spec_from_file_location(f"scene_config_{name}", cfg_path)
    cfg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cfg)
    for attr in ("GRID_CELLS", "LOCATIONS"):
        if not hasattr(cfg, attr):
            print(tr(f"⚠️  scenes/{name}/config.py に {attr} が定義されていません",
                     f"⚠️  {attr} is not defined in scenes/{name}/config.py"))
            sys.exit(1)
    return xml, cfg


def start_dialogue_thread(controller, system_prompt, args,
                          audio_bridge=None, status_cb=None):
    from dialogue.realtime_client import RealtimeDialogue

    client = RealtimeDialogue(
        controller,
        system_prompt,
        model=args.model,
        voice=args.voice,
        mic_device=args.mic_device,
        out_device=args.out_device,
        allow_barge_in=args.barge_in,
        audio_bridge=audio_bridge,     # VR プラグイン用（未使用なら None）
        status_cb=status_cb,
    )

    def runner():
        try:
            asyncio.run(client.run())
        except Exception as e:  # noqa: BLE001 — 対話側の失敗を表に出す
            print(tr(f"\n[dialogue] 異常終了: {e}", f"\n[dialogue] stopped with an error: {e}"))
            print(tr("[dialogue] シミュレーションは動作し続けています。--text モードでの動作確認もできます。",
                     "[dialogue] The simulation keeps running. You can also try the robot in --text mode."))

    th = threading.Thread(target=runner, daemon=True, name="dialogue")
    th.start()
    return th


TEXT_HELP = """
テキストモードのコマンド:
  m <動作名>      動作を再生 例: m wave        （list で動作一覧）
  go <位置名>     プリセット位置へ移動 例: go center （list で位置一覧）
  w/s <歩数>      前進/後退 N 歩 例: w 3
  a/d <回数>      左旋回/右旋回 N 回 例: a 2
  stop            動作・移動を停止
  st              状態を表示
  list            動作・位置プリセットの一覧
  h               ヘルプ
  q               終了
"""

TEXT_HELP_EN = """
Text-mode commands:
  m <motion>      play a motion             e.g. m wave       (list shows all motions)
  go <location>   walk to a preset location e.g. go register  (list shows all locations)
  w/s <steps>     walk N steps forward / backward   e.g. w 3
  a/d <count>     turn left / right N times         e.g. a 2
  stop            stop the motion or movement
  st              show the robot's status
  list            list the motions and preset locations
  h               help
  q               quit
"""


def start_text_thread(controller):
    def repl():
        print(tr(TEXT_HELP, TEXT_HELP_EN))
        while True:
            try:
                line = input("> ").strip()
            except (EOFError, KeyboardInterrupt):
                os._exit(0)
            if not line:
                continue
            cmd, *rest = line.split()
            arg = rest[0] if rest else ""
            if cmd == "q":
                os._exit(0)
            elif cmd == "h":
                print(tr(TEXT_HELP, TEXT_HELP_EN))
            elif cmd == "list":
                print(tr("動作プリセット:", "Motion presets:"))
                for k, v in motion_descriptions().items():
                    print(f"  {k:<26} {v}")
                print(tr("位置プリセット:", "Location presets:"))
                for k, v in controller.locations.items():
                    print(f"  {k:<16} cell={v['cell']}  {lang.desc(v)}")
            elif cmd == "m":
                print(controller.command_motion(arg))
            elif cmd == "go":
                print(controller.command_move_to(arg))
            elif cmd in ("w", "s", "a", "d"):
                n = int(arg) if arg.isdigit() else 1
                direction = {"w": "forward", "s": "backward",
                             "a": "turn_left", "d": "turn_right"}[cmd]
                print(controller.command_walk(direction, n))
            elif cmd == "stop":
                print(controller.command_stop())
            elif cmd == "st":
                print(controller.status())
            else:
                print(tr("不明なコマンドです。h でヘルプを表示します",
                         "Unknown command. Type h for help."))

    th = threading.Thread(target=repl, daemon=True, name="text-repl")
    th.start()
    return th


def list_audio_devices():
    import sounddevice as sd

    print(sd.query_devices())


class UserModelControl:
    """矢印キーで人間モデル（mocap body "user"）を移動・旋回させる。

    ↑/↓ = 向いている方向へ前進/後退、←/→ = 左/右旋回。
    シーンに "user" ボディが無い場合は何もしない。
    """

    STEP = 0.15                    # 1 キー押下あたりの移動量 (m)
    TURN = math.radians(15)        # 1 キー押下あたりの旋回量
    KEY_RIGHT, KEY_LEFT, KEY_DOWN, KEY_UP = 262, 263, 264, 265  # GLFW

    BODY_R = 0.22                  # 人間モデルの半径（家具との最小距離）

    def __init__(self, model, data, bounds=((-1.8, 1.8), (-0.85, 8.5))):
        bid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, "user")
        self.mid = int(model.body_mocapid[bid]) if bid >= 0 else -1
        self.data = data
        self.bounds = bounds
        self.obstacles = self._collect_obstacles(model)
        if self.mid >= 0:
            q = data.mocap_quat[self.mid]
            self.yaw = 2.0 * math.atan2(q[3], q[0])   # シーン XML の初期向きを引き継ぐ
        else:
            self.yaw = 0.0

    @staticmethod
    def _collect_obstacles(model):
        """シーンの静的な家具・壁の footprint (cx, cy, hx, hy) を自動収集する。

        worldbody 直下の衝突可能な box / cylinder のうち、人の胴体の高さに
        かかるものだけを対象にする（棚・テーブル・レジ・パーティション等）。
        これで人間モデルが家具をすり抜けなくなる。"""
        obs = []
        for g in range(model.ngeom):
            if model.geom_bodyid[g] != 0:          # ロボット等の可動ボディは除外
                continue
            if model.geom_contype[g] == 0:         # 装飾・マーカー（衝突なし）は除外
                continue
            gtype = model.geom_type[g]
            x, y, z = model.geom_pos[g]
            if gtype == mujoco.mjtGeom.mjGEOM_BOX:
                hx, hy, hz = model.geom_size[g]
            elif gtype == mujoco.mjtGeom.mjGEOM_CYLINDER:
                hx = hy = model.geom_size[g][0]
                hz = model.geom_size[g][1]
            else:                                   # 床 plane など
                continue
            top, bottom = z + hz, z - hz
            if top < 0.25 or bottom > 1.2:          # 胴体の高さにかからない物は無視
                continue
            obs.append((float(x), float(y), float(hx), float(hy)))
        return obs

    def _blocked(self, x, y):
        r = self.BODY_R
        return any(abs(x - cx) < hx + r and abs(y - cy) < hy + r
                   for cx, cy, hx, hy in self.obstacles)

    def key_callback(self, keycode):
        if self.mid < 0:
            return False
        if keycode == self.KEY_UP:
            self._move(+self.STEP)
        elif keycode == self.KEY_DOWN:
            self._move(-self.STEP)
        elif keycode == self.KEY_LEFT:
            self._turn(+self.TURN)
        elif keycode == self.KEY_RIGHT:
            self._turn(-self.TURN)
        else:
            return False
        return True

    def _move(self, step):
        (x0, x1), (y0, y1) = self.bounds
        p = self.data.mocap_pos[self.mid]
        nx = min(x1, max(x0, p[0] + step * math.cos(self.yaw)))
        ny = min(y1, max(y0, p[1] + step * math.sin(self.yaw)))
        if self._blocked(nx, ny):                  # 家具の中には入らない
            return
        p[0], p[1] = nx, ny

    def _turn(self, dyaw):
        self.yaw += dyaw
        self.data.mocap_quat[self.mid] = [
            math.cos(self.yaw / 2), 0.0, 0.0, math.sin(self.yaw / 2)]


class ViewControl:
    """Z キーで視点を切り替える（フリー視点 → シーン内の固定カメラを順番に）。

    固定カメラはシーン XML の <camera> 定義から自動的に収集する
    （store シーンでは overview / ego_view / user_eye / counter）。
    """

    KEY_Z = 90  # GLFW: 'Z'
    LABELS = {                     # カメラ名 -> (日本語, English)
        "overview":  ("全体視点 (overview)", "Whole-shop view (overview)"),
        "ego_view":  ("ロボット視点 (ego_view)", "Robot's view (ego_view)"),
        "user_eye":  ("お客様視点 (user_eye)", "Customer's view (user_eye)"),
        "counter":   ("店内俯瞰 (counter)", "Bird's-eye view (counter)"),
    }

    def __init__(self, model, free_cam=([0.0, 2.5, 0.8], 7.5, -50, -25)):
        self.viewer = None
        self.idx = 0
        self.free_cam = free_cam
        self.cams = [(tr("フリー視点", "Free view"), -1, None)]
        for cid in range(model.ncam):
            name = mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_CAMERA, cid)
            label = tr(*self.LABELS[name]) if name in self.LABELS else name
            self.cams.append((label, cid, name))

    def _apply(self):
        label, cid, _ = self.cams[self.idx]
        cam = self.viewer.cam
        if cid < 0:
            cam.type = mujoco.mjtCamera.mjCAMERA_FREE
            lookat, dist, az, el = self.free_cam
            cam.lookat[:] = lookat
            cam.distance = dist
            cam.azimuth = az
            cam.elevation = el
        else:
            cam.type = mujoco.mjtCamera.mjCAMERA_FIXED
            cam.fixedcamid = cid
        print(f"[view] {label}")

    def start_at(self, name):
        """起動時の視点をカメラ名で指定する（無ければフリー視点）。"""
        self.idx = 0
        for i, (_, _, nm) in enumerate(self.cams):
            if nm == name:
                self.idx = i
                break
        self._apply()

    def key_callback(self, keycode):
        if keycode != self.KEY_Z or self.viewer is None:
            return False
        self.idx = (self.idx + 1) % len(self.cams)
        self._apply()
        return True


def main():
    # settings.txt を先に読む（ROBOT_LANG で --help の表示言語も決まるため）
    load_env_file()

    p = argparse.ArgumentParser(description="G1 robot dialogue system")
    p.add_argument("--text", action="store_true",
                   help=tr("テキストコマンドモード（API キー/マイク不要）",
                           "text command mode (no API key or microphone needed)"))
    p.add_argument("--lang", default=None, type=str.lower, choices=["en", "ja"],
                   help=tr("対話と表示の言語（デフォルト: settings.txt の ROBOT_LANG または en）",
                           "language of the dialogue and the console "
                           "(default: ROBOT_LANG in settings.txt, or en)"))
    p.add_argument("--scene", default=None,
                   help=tr("シーン名（デフォルト: settings.txt の SCENE または store）",
                           "scene name (default: SCENE in settings.txt, or store)"))
    p.add_argument("--model", default=None,
                   help=tr("Realtime モデル名（デフォルト: gpt-realtime）",
                           "Realtime model name (default: gpt-realtime)"))
    p.add_argument("--voice", default=None,
                   help=tr("音声ボイス（デフォルト: marin。cedar/alloy/shimmer など）",
                           "voice (default: marin; also cedar, alloy, shimmer, ...)"))
    p.add_argument("--mic-device", default=None,
                   help=tr("マイクのデバイス番号または名前の一部",
                           "microphone device number, or part of its name"))
    p.add_argument("--out-device", default=None,
                   help=tr("スピーカーのデバイス番号または名前の一部",
                           "speaker device number, or part of its name"))
    p.add_argument("--barge-in", action="store_true",
                   help=tr("ロボット発話中の音声割り込みを許可（ヘッドホン使用時のみ推奨）",
                           "let your voice interrupt the robot while it is speaking "
                           "(recommended only with headphones)"))
    p.add_argument("--vr", action="store_true",
                   help=tr("PICO VR ブリッジを起動（settings.txt の VR=1 でも可。plugin/ 参照）",
                           "start the PICO VR bridge (VR=1 in settings.txt also works; see plugin/)"))
    p.add_argument("--list-audio", action="store_true",
                   help=tr("オーディオデバイス一覧を表示して終了", "list the audio devices and exit"))
    args = p.parse_args()

    if args.list_audio:
        list_audio_devices()
        return

    # ── 言語（--lang > settings.txt の ROBOT_LANG > 英語）──
    if args.lang:
        lang.set_language(args.lang)
    else:
        raw = os.environ.get(lang.ENV_KEY, "").strip()
        if raw and lang.normalize(raw) is None:
            print(f"⚠️  {lang.ENV_KEY}={raw} is not a known language (use en or ja); "
                  f"using {lang.DEFAULT}. / 言語は en か ja で指定してください")
    print(tr(f"言語: 日本語（プロンプト: {lang.PROMPT_FILES['ja']}）"
             "  ※ English: settings.txt に ROBOT_LANG=en、または --lang en",
             f"Language: English (prompt: {lang.PROMPT_FILES['en']})"
             "  * 日本語: ROBOT_LANG=ja in settings.txt, or --lang ja"))

    for dev in ("mic_device", "out_device"):
        v = getattr(args, dev)
        if v is not None and str(v).isdigit():
            setattr(args, dev, int(v))

    scene_name = args.scene or os.environ.get("SCENE", "store")
    print(tr(f"シーン '{scene_name}' を読み込み中...", f"Loading scene '{scene_name}'..."))
    scene_xml, scene_cfg = load_scene(scene_name)
    model = mujoco.MjModel.from_xml_path(scene_xml)
    data = mujoco.MjData(model)
    mujoco.mj_resetDataKeyframe(model, data, 0)

    controller = RobotController(
        MOTION_DIR, scene_cfg.LOCATIONS, scene_cfg.GRID_CELLS,
        walk_bounds=getattr(scene_cfg, "WALK_BOUNDS", ((-1.3, 1.3), (-0.6, 6.5))),
        start=getattr(scene_cfg, "START", None))
    # ウィンドウ表示の最初の 1 フレーム目から自然な直立姿勢にする
    controller.write_qpos(data.qpos)
    mujoco.mj_forward(model, data)

    # ── VR プラグイン（任意・plugin/ に分離）──────────────────
    # --vr または settings.txt の VR=1 のときだけ読み込む
    vr_bridge = None
    if args.vr or os.environ.get("VR", "").strip().lower() in ("1", "true", "on"):
        import plugin
        vr_bridge = plugin.attach(model, data)
    # ────────────────────────────────────────────────────────

    if args.text:
        start_text_thread(controller)
    else:
        if not os.environ.get("OPENAI_API_KEY"):
            print(tr("⚠️  OPENAI_API_KEY が設定されていません。",
                     "⚠️  OPENAI_API_KEY is not set."))
            print(tr("   settings.example.txt を settings.txt という名前でコピーし、API キーを記入してください",
                     "   Copy settings.example.txt to settings.txt and write your API key in it."))
            print(tr("   API キーなしで試す場合はテキストモード: --text",
                     "   To try it without an API key, use text mode: --text"))
            sys.exit(1)
        from dialogue.prompts import build_system_prompt
        system_prompt = build_system_prompt(scene_cfg.LOCATIONS)
        start_dialogue_thread(controller, system_prompt, args,
                              audio_bridge=vr_bridge.audio if vr_bridge else None,
                              status_cb=vr_bridge.set_status if vr_bridge else None)

    user_ctl = UserModelControl(
        model, data, bounds=getattr(scene_cfg, "USER_BOUNDS", ((-1.8, 1.8), (-0.85, 8.5))))
    view_ctl = ViewControl(
        model, free_cam=getattr(scene_cfg, "FREE_CAM", ([0.0, 2.5, 0.8], 7.5, -50, -25)))

    def on_key(keycode):
        if not view_ctl.key_callback(keycode):
            user_ctl.key_callback(keycode)

    try:
        # UI パネルは非表示で起動（Tab / Shift+Tab で再表示できる）
        viewer_ctx = mujoco.viewer.launch_passive(
            model, data, show_left_ui=False, show_right_ui=False,
            key_callback=on_key)
    except RuntimeError as e:
        if sys.platform == "darwin":
            print(tr(f"\nMuJoCo ウィンドウの起動に失敗しました: {e}",
                     f"\nFailed to open the MuJoCo window: {e}"))
            print(tr("macOS では mjpython で実行してください:  mjpython main.py",
                     "On macOS, run it with mjpython:  mjpython main.py"))
            sys.exit(1)
        raise

    dt = 1.0 / SIM_FPS
    with viewer_ctx as viewer:
        view_ctl.viewer = viewer
        # 起動時はお客様視点（user_eye）。Z キーでフリー視点や他カメラに切り替え可能
        view_ctl.start_at("user_eye")
        print(tr("シミュレーションウィンドウを開きました（ドラッグで回転 / 右ドラッグで平行移動 / ホイールでズーム）",
                 "Simulation window opened (drag: rotate / right-drag: pan / wheel: zoom)"))
        print(tr("Z キー: 視点切り替え / 矢印キー: 人間モデルを操作（↑↓ = 前進/後退, ←→ = 旋回）",
                 "Z key: switch view / arrow keys: move the human model (↑↓ = forward/back, ←→ = turn)"))
        prev = time.perf_counter()
        while viewer.is_running():
            t0 = time.perf_counter()
            # 実際に経過した時間だけ進める。固定 dt だと描画が追いつかないマシンで
            # シミュレーションがスローモーションになり、移動がいつまでも終わらない。
            # 大きなコマ落ちで飛びすぎないよう 0.2 秒で頭打ちにする。
            # 対話相手（人間モデル）の位置を毎フレーム渡す。待機中は自動でこちらを向く。
            if user_ctl.mid >= 0:
                controller.set_user_pos(data.mocap_pos[user_ctl.mid][:2])
            controller.step(min(t0 - prev, 0.2))
            prev = t0
            controller.write_qpos(data.qpos)
            mujoco.mj_forward(model, data)
            if vr_bridge is not None:      # VR: 姿勢の配信とユーザー位置の反映
                vr_bridge.tick()
            viewer.sync()
            rest = dt - (time.perf_counter() - t0)
            if rest > 0:
                time.sleep(rest)
    print(tr("ウィンドウが閉じられました。終了します。", "Window closed. Exiting."))


if __name__ == "__main__":
    import mujoco.viewer  # noqa: E402  （--list-audio をディスプレイ無しでも使えるよう遅延 import）

    main()
