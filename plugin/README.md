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

### 更新レート・遅延の計測

PC 側は 5 秒ごとに自動で出力します:

```
[vr] 5s: 物体更新 50.0Hz生成 / 50.0Hz送信 | mic 受信216/通過43 / robot声 180f
```

ヘッドセット側も同じ間隔で出力します:

```bash
adb logcat -s Unity:I | grep diag
# [diag] 物体更新 49.8Hz 受信 / 49.8Hz 適用 / ロス 0.2% | 往復遅延 24ms(max 61) | 描画 90.0fps
```

- **描画 fps**: ヘッドセット内の描画レート（頭の追従は常にこのレート。
  ネットワークとは無関係なので、酔いには影響しない）
- **物体更新**: ロボット姿勢の到達レート。MuJoCo 側が 50Hz なので上限も 50Hz。
  クライアントは 90fps で補間するため、50Hz でも動きは連続的に見える
- **往復遅延**: ヘッドセット → PC → ヘッドセットの実測往復時間（LAN で 15〜40ms）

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

## 本体プログラムとの結合点（他のコードへ移植するとき）

VR 機能は plugin/ に閉じており、本体側の変更は**下の 4 か所だけ**です。
`--vr` を付けずに起動した場合、plugin は import すらされません。

```python
# main.py

# ① 引数（1 行）
p.add_argument("--vr", action="store_true", help="PICO VR ブリッジを起動")

# ② 起動時（3 行）— VR 指定時のみ plugin を読み込む
vr_bridge = None
if args.vr or os.environ.get("VR", "").lower() in ("1", "true", "on"):
    import plugin
    vr_bridge = plugin.attach(model, data)

# ③ 対話クライアントへ音声入出力と状態通知を渡す（2 行）
RealtimeDialogue(...,
                 audio_bridge=vr_bridge.audio if vr_bridge else None,
                 status_cb=vr_bridge.set_status if vr_bridge else None)

# ④ ビューアの毎フレーム（2 行）
if vr_bridge is not None:
    vr_bridge.tick()
```

対話クライアント側（`dialogue/realtime_client.py`）は VR を知りません。
汎用の差し替え口を 2 つ持つだけです:

- `audio_bridge` … 省略時は sounddevice（ローカルのマイク／スピーカー）。
  渡す場合は `mic_q(Queue) / play(bytes) / speaking() / clear()` を実装した任意の
  オブジェクトでよい
- `status_cb` … 接続状態を文字列で通知するコールバック（省略可）

シーン側は `scenes/<名前>/scene.xml` に mocap ボディ
`user_lhand` / `user_rhand` を置くだけです（**既定は alpha 0 で非表示**なので、
VR を使わない構成でも見た目に影響しません。plugin.attach() が VR 起動時にだけ
表示に切り替え、同時に人形を隠します）。

`robot_sim/`（動作再生・歩行）と `dialogue/prompts.py` は VR 対応で
**一切変更していません**。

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
