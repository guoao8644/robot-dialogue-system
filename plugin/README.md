# VR プラグイン（PICO 対応）

PICO ヘッドセット内で **お客様（user model）の視点**に入り、G1 ロボットと
音声で会話・移動できるようにするプラグインです。

```
┌─ PC ──────────────────────────────┐    WiFi (UDP)    ┌─ PICO ──────────────────┐
│ main.py --vr                      │ ◄──────────────► │ RobotStoreVR.apk (Unity) │
│  ├ MuJoCo シミュレーション         │ 位姿50Hz/音声22k │  ├ 同じ店舗を表示         │
│  ├ GPT-Realtime（音声対話・制御）  │  自動発見        │  ├ G1 を位姿で再現        │
│  └ plugin/vr_server.py (ブリッジ) │                  │  └ マイク/空間音声        │
└───────────────────────────────────┘                  └─────────────────────────┘
```

- ロボット同期は「全 30 リンクのワールド位姿を配信」方式。Unity 側に関節・IK は不要
- ユーザーの移動は HMD + 左スティック（右スティックで旋回）。結果の (x, y, yaw) が
  サーバーへ送られ、MuJoCo の user model に反映される
- 音声は同じ UDP ソケットで双方向ストリーミング。ロボットの声はロボットの
  頭の位置から聞こえる（空間音声）。サーバー IP の入力は不要（自動発見）

Unity クライアントは aquarium-vr-guide の PicoAquariumClient から移植
（実績のある StateClient / 音声 / 座標変換をそのまま使用）。

## 使い方

### PC 側

```bash
python main.py --vr          # または settings.txt に VR=1（macOS: mjpython）
```

### PICO 側（初回のみインストール）

1. PICO を開発者モードにして USB 接続（USB デバッグを許可）
2. `adb install -r plugin/PicoStoreClient/Builds/RobotStoreVR.apk`
3. ヘッドセット内の「提供元不明のアプリ」から **RobotStoreVR** を起動

起動すると自動でサーバーを発見し、店舗の入口（お客様の位置）にスポーンします。
PC と PICO は**同じ WiFi** に接続してください。

### つながらないとき

- **別サブネットのとき**（例: PC 192.168.11.x / PICO 192.168.127.x）: ブロードキャスト
  発見が届かないので、PC の IP をヘッドセットに書き込む（再ビルド不要・1 回だけ）:

  ```bash
  adb shell "echo <PCのIP> > /sdcard/Android/data/com.demo.robotstorevr/files/server_ip.txt"
  ```

- **macOS のファイアウォール**: 初回の `mjpython main.py --vr` 起動時に
  「着信接続を許可しますか？」のダイアログが出たら**許可**を選ぶ。
  ダイアログを逃した場合はターミナルで（1 回だけ）:

  ```bash
  sudo /usr/libexec/ApplicationFirewall/socketfilterfw --add \
    "$(pwd)/.venv/lib/python3.12/site-packages/mujoco/MuJoCo_(mjpython).app"
  sudo /usr/libexec/ApplicationFirewall/socketfilterfw --unblockapp \
    "$(pwd)/.venv/lib/python3.12/site-packages/mujoco/MuJoCo_(mjpython).app"
  ```

- ヘッドセット側のログ確認: `adb logcat -s Unity:I | grep StoreVrClient`
  （`connected=True server=<PCのIP>` になれば接続完了）

| PICO 操作 | |
|------|------|
| 左スティック | 移動 |
| 右スティック | 旋回 |
| 左メニューボタン | 設定（スムーズ移動 ↔ テレポート切替） |
| 話す | そのまま話せばロボットに聞こえる（ロボットの返事は頭部から空間再生） |

### ヘッドセットなしで動作確認

```bash
# ターミナル1
python main.py --text --vr
# ターミナル2
python plugin/vr_mock_client.py
```

ウィンドウ内の人間モデルが円を描いて歩けば、位姿同期が機能しています。

## APK のビルド（再ビルドが必要なとき）

Unity 6000.5.0f1（Android Build Support 付き）で:

```bash
# シーン JSON を最新化して Unity プロジェクトへ
python plugin/export_scene.py
cp plugin/scene_geoms.json plugin/PicoStoreClient/Assets/Models/

# バッチビルド（または Unity Editor で Tools > Store VR > 0. Build Everything）
/Applications/Unity/Hub/Editor/6000.5.0f1/Unity.app/Contents/MacOS/Unity \
  -batchmode -quit -projectPath plugin/PicoStoreClient \
  -executeMethod StoreClientSetup.BatchBuild -logFile plugin/PicoStoreClient/build.log
```

出力: `plugin/PicoStoreClient/Builds/RobotStoreVR.apk`
（パッケージ名 com.demo.robotstorevr — AquariumVR とは別アプリとして共存できます）

## ファイル構成

```
plugin/
├── vr_server.py           VRBridge（UDP サーバー + 音声リサンプル + mocap 反映）
├── vr_mock_client.py      ヘッドセットなしの動作確認用クライアント
├── export_scene.py        シーン JSON 書き出し（Unity の店舗生成が読む）
├── PROTOCOL.md            通信プロトコル仕様
└── PicoStoreClient/       Unity プロジェクト（PICO 用）
    ├── Assets/Scripts/    StoreVrClient + StateClient/音声/座標変換（移植）
    ├── Assets/Editor/     StoreClientSetup（シーン生成 + APK ビルド）
    └── Builds/            RobotStoreVR.apk
```

本体側の接続点は main.py の `--vr` 分岐と RealtimeDialogue の `audio_bridge` のみ。
VR を使わない起動では一切読み込まれません。
