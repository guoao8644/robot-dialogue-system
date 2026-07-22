"""VR モッククライアント — ヘッドセットなしでブリッジの動作確認をする。

PICO の Unity クライアントの代わりに UDP で接続し、
  - ロボット位姿 WorldState の受信を確認（自動発見と同じ手順: 送れば返ってくる）
  - ユーザー位姿（円を描いて歩く）を送信 → MuJoCo の人間モデルが動く
  - 22.05kHz のマイク PCM フレームを送信
  - ロボット音声フレーム（0xA1, src="robot"）の受信量を表示

使い方:
  ターミナル1: python main.py --text --vr     (macOS: mjpython)
  ターミナル2: python plugin/vr_mock_client.py
"""
import json
import math
import socket
import struct
import sys
import time


def run(host="127.0.0.1", port=9101, seconds=10.0):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(0.5)
    server = (host, port)
    print(f"送信先: {server}")

    t0 = time.monotonic()
    state_frames = 0
    voice_frames = 0
    first_body = None
    mic = bytes([0xA1, 4]) + b"user" + struct.pack("<HH", 0, 512) + b"\x00" * 1024

    while time.monotonic() - t0 < seconds:
        t = time.monotonic() - t0
        # 入口付近で小さな円を描いて歩く（mj 座標）
        pose = {"device": "mock", "head": {
            "pos": [1.8 + 0.3 * math.cos(t), 0.3 * math.sin(t), 1.1],
            "yaw": math.pi + 0.3 * math.sin(t * 0.7)}}
        sock.sendto(json.dumps(pose).encode(), server)
        sock.sendto(mic, server)
        try:
            data, _ = sock.recvfrom(65536)
        except socket.timeout:
            continue
        if data[:1] == b"\xa1":
            voice_frames += 1
            continue
        try:
            ws = json.loads(data.decode())
        except Exception:
            continue
        if ws.get("bodies"):
            state_frames += 1
            if first_body is None:
                first_body = ws["bodies"][0]
                print(f"WorldState 受信開始: bodies={len(ws['bodies'])} "
                      f"you={ws.get('you')} 例={first_body['n']} p={first_body['p']}")
        time.sleep(0.02)

    dur = time.monotonic() - t0
    print(f"\n--- {dur:.1f}s の結果 ---")
    print(f"WorldState: {state_frames} frames")
    print(f"ロボット音声: {voice_frames} frames")
    assert state_frames > 0, "WorldState が届いていません"
    print("モッククライアント OK")


if __name__ == "__main__":
    host = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
    run(host)
