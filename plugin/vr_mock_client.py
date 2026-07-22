"""VR モッククライアント — ヘッドセットなしでブリッジの動作確認をする。

PICO の Unity クライアントの代わりに WebSocket で接続し、
  - シーン情報とロボット位姿の受信を確認
  - ユーザー位姿（円を描いて歩く）を送信 → MuJoCo の人間モデルが動く
  - 無音のマイク PCM を送信
  - ロボット音声 PCM の受信量を表示
する。

使い方:
  ターミナル1: python main.py --text --vr     (macOS: mjpython)
  ターミナル2: python plugin/vr_mock_client.py
"""
import asyncio
import json
import math
import sys
import time


async def run(url="ws://localhost:8765", seconds=10.0):
    import websockets

    print(f"接続中: {url}")
    async with websockets.connect(url, max_size=2 ** 22) as ws:
        robot_frames = 0
        voice_bytes = 0
        scene = None
        t0 = time.monotonic()
        silence = bytes([0x01]) + b"\x00" * 2400  # 50ms の無音マイク

        async def sender():
            while time.monotonic() - t0 < seconds:
                t = time.monotonic() - t0
                # 入口付近で小さな円を描いて歩く
                x = 1.8 + 0.3 * math.cos(t)
                y = 0.0 + 0.3 * math.sin(t)
                yaw = math.pi + 0.3 * math.sin(t * 0.7)
                await ws.send(json.dumps({"type": "pose", "x": x, "y": y, "yaw": yaw}))
                await ws.send(silence)
                await asyncio.sleep(0.05)

        send_task = asyncio.create_task(sender())
        try:
            while time.monotonic() - t0 < seconds:
                msg = await asyncio.wait_for(ws.recv(), timeout=2.0)
                if isinstance(msg, bytes):
                    if msg[:1] == b"\x02":
                        voice_bytes += len(msg) - 1
                    continue
                ev = json.loads(msg)
                if ev.get("type") == "scene":
                    scene = ev
                    print(f"scene 受信: geoms={len(ev['geoms'])} "
                          f"robot_bodies={len(ev['robot_bodies'])}")
                elif ev.get("type") == "robot":
                    robot_frames += 1
                    if robot_frames == 1:
                        b0 = ev["bodies"][0]
                        print(f"robot 位姿 受信開始: {b0['n']} p={b0['p']}")
        finally:
            send_task.cancel()

        dur = time.monotonic() - t0
        print(f"\n--- {dur:.1f}s の結果 ---")
        print(f"scene: {'OK' if scene else 'なし'}")
        print(f"robot 位姿: {robot_frames} frames ({robot_frames / dur:.1f} Hz)")
        print(f"ロボット音声: {voice_bytes} bytes")
        assert scene and robot_frames > 0
        print("モッククライアント OK")


if __name__ == "__main__":
    url = sys.argv[1] if len(sys.argv) > 1 else "ws://localhost:8765"
    asyncio.run(run(url))
