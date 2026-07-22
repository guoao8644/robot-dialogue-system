# VR プラグイン（PICO 対応）

PICO ヘッドセット内で **お客様（user model）の視点**に入り、G1 ロボットと
音声で会話・移動できるようにするプラグインです。

方式は「PICO 上の Unity アプリ + 状態同期」：

```
┌─ PC ──────────────────────────────┐      WiFi       ┌─ PICO ─────────────────┐
│ main.py --vr                      │  WebSocket 1本   │ Unity アプリ            │
│  ├ MuJoCo シミュレーション         │ ◄──────────────► │  ├ 同じシーンを表示      │
│  ├ GPT-Realtime（音声対話・制御）  │  位姿30Hz/音声    │  ├ ロボットを位姿で再現  │
│  └ plugin/vr_server.py (ブリッジ) │                  │  └ マイク/スピーカー     │
└───────────────────────────────────┘                  └────────────────────────┘
```

- ロボットの同期は「全リンクのワールド位姿を 30Hz で送る」方式。
  Unity 側に関節・IK の実装は不要（Transform を置くだけ）
- ユーザーの移動はヘッドセット + コントローラースティックを Unity 側で合成し、
  結果の (x, y, yaw) を送り返す → MuJoCo の user model に反映
- 音声は同じ WebSocket で PCM を双方向ストリーミング。
  ロボットの声はロボットの位置から聞こえる（空間音声）

ストリーミング（WiVRn 等）方式を採らなかった理由: WiVRn サーバーは Linux 専用で
Mac/Windows では動かず、さらに MuJoCo を OpenXR 対応のステレオレンダラーに
改造する必要があり、実装量が最も大きいため。

## 使い方（PC 側）

```bash
python main.py --vr          # または settings.txt に VR=1
```

起動すると `ws://<PCのIP>:8765` で待ち受けます（ポートは `VR_PORT` で変更可）。
VR を使わないときは今までどおり `--vr` なしで起動すれば、このプラグインは
一切読み込まれません。

### ヘッドセットなしで動作確認

```bash
# ターミナル1
python main.py --text --vr
# ターミナル2
python plugin/vr_mock_client.py
```

ウィンドウ内の人間モデルが円を描いて歩けば、位姿同期が機能しています。

## Unity（PICO）クライアントの作り方

1. `python plugin/export_scene.py` で `plugin/scene_geoms.json` を書き出す
2. Unity プロジェクト（URP + PICO Unity Integration SDK）を作成
3. `scene_geoms.json` を読んでプリミティブ（Cube/Cylinder/Sphere）を並べる
   エディタスクリプトを書く（box の size は half-extents → scale は 2 倍）
4. G1 の各リンク STL（`scenes/g1/assets/*.STL`）を FBX 等に変換して取り込み、
   `robot_bodies` の名前どおりの GameObject にする
5. WebSocket（NativeWebSocket など）で接続し、`robot` メッセージの位姿を
   毎フレーム各 GameObject に適用する（座標変換は `PROTOCOL.md` 参照）
6. XR Origin の位置 + 左スティック移動を合成して `pose` を 20Hz で送信
7. マイクを 24kHz PCM16 で取得して `0x01` プレフィックスで送信、
   `0x02` の受信 PCM はロボット頭部の AudioSource でストリーミング再生

プロトコルの詳細: [PROTOCOL.md](PROTOCOL.md)

> aquarium-vr-guide プロジェクトの `PicoAquariumClient`（Unity）と
> `vr_server/` は同じ考え方の実装なので、移植のベースにできます。

## ファイル構成

```
plugin/
├── vr_server.py        VRBridge（WebSocket サーバー + 音声ブリッジ）
├── vr_mock_client.py   ヘッドセットなしの動作確認用クライアント
├── export_scene.py     Unity 用シーン JSON 書き出し
├── PROTOCOL.md         通信プロトコル仕様
└── README.md           このファイル
```

本体側の変更は main.py の `--vr` 分岐と、RealtimeDialogue の
`audio_bridge`（マイク/スピーカーの差し替え口）のみ。
