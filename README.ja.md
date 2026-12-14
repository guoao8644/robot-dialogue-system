[English](README.md) | **日本語**

# G1 ロボット音声対話システム

MuJoCo 上の Unitree G1 ロボットと、GPT-Realtime で音声対話するプログラムです。
マイクに話しかけると、GPT がロボットの**動作**（39 種）と**移動**（店内 5 箇所）を制御します。

```
あなたの声 → GPT-Realtime → ロボットが答えて動く（MuJoCo シミュレーション）
```

**動作要件**

- **Python 3.10 以上**（3.12 推奨・動作確認済み。`python --version` で確認）
- macOS / Windows
- マイクとヘッドホン
- OpenAI API キー（Realtime API が使えるもの）

---

## 1. インストール（3 ステップ）

プロジェクトのフォルダでターミナルを開いて実行します：

```bash
python -m venv .venv
.venv\Scripts\activate             # macOS: source .venv/bin/activate
pip install -r requirements.txt

copy settings.example.txt settings.txt    # macOS: cp settings.example.txt settings.txt
```

`settings.txt` を開いて自分の OpenAI API キーを記入します：

```
OPENAI_API_KEY=sk-xxxxxxxx
ROBOT_LANG=ja
VOICE=marin
```

> `settings.txt` は git に上がらないので、キーを書いても安全です。

> **`ROBOT_LANG=ja` を忘れずに。** 既定は英語（`en`）なので、そのままだとロボットは英語で
> 話します。この README は日本語モード（`ROBOT_LANG=ja`）の画面で説明しています。

## 2. 実行

```bash
python main.py         # Windows（macOS: mjpython main.py）
```

> インストール①の仮想環境を有効化したターミナルで実行してください。

ウィンドウが開いて `🎤 話しかけてください` と出たら、マイクに話すだけです。

**あなたの役どころは「部長」**です（`prompt.txt` の設定）。売り場に立つ店員ロボット
「ジーワン」に商品レイアウトの変更を指示すると、ロボットはいったん受け止めたうえで、
売り場で見てきたことを根拠に懸念や代案を返してきます。

- 「こんにちは」 → 手を振って挨拶
- 「**入口脇の平台に、洗剤を山積みにしようと思うんだ**」 → 本題。受け止め → 質問 → 懸念と代案
- 「**棚の前まで案内して**」 → 実際にそこまで歩いて移動する
- 「**ここまで来て**」 → あなた（部長）が立っている場所まで歩いてくる
- 「3歩前に進んで」「止まって」 なども OK

矢印キーで部長の立ち位置を動かしてから「ここまで来て」と言うと分かりやすいです。

**ヘッドホン推奨**。ロボットが話し終わってから話しかけてください。

| ウィンドウ操作 | |
|------|------|
| `Z` | 視点切り替え（起動時はお客様視点。フリー → ロボット視点 → …） |
| `↑↓←→` | お客様（人間モデル）を移動・旋回 |
| マウス | ドラッグで回転、ホイールでズーム |

**API キーなしで試す**（テキストで操作）：

```bash
python main.py --text       # macOS: mjpython main.py --text
# m wave / go register / w 3 / stop / q などのコマンドで操作
```

### 言語の切り替え（英語 / 日本語）

既定は**英語**です。日本語にするには `settings.txt` に `ROBOT_LANG=ja` と書くか、
`--lang ja` を付けて起動します（起動オプションが `settings.txt` より優先）。

| | `ROBOT_LANG=en`（既定） | `ROBOT_LANG=ja` |
|------|------|------|
| プロンプト | `prompt_en.txt` | `prompt.txt` |
| GPT に渡すツール定義、動作・場所の説明文 | 英語 | 日本語 |
| 音声認識 | 英語 | 日本語 |
| ターミナルの表示 | 英語 | 日本語 |

## 3. カスタマイズ

| 変えたいもの | 編集するファイル |
|------|------|
| ロボットの役割・お店の設定・ツアー・会話ルール | **`prompt.txt`**（英語モードは `prompt_en.txt`） |
| 使う動作の種類（39 種から選ぶ） | `robot_sim/presets.py` |
| 移動できる場所 | `scenes/store/config.py` |
| 店内の環境（棚・商品など） | `scenes/store/scene.xml` |

プロンプトは普通のテキストファイルです。編集して保存 → 再起動するだけで反映されます。
`{motions}` と `{locations}` の部分には一覧が自動で挿入されます。

```
robot-dialogue-system/
├── prompt.txt      ★ ロボットの人格・ルール（まずここを編集）
├── prompt_en.txt     同じ内容の英語版（ROBOT_LANG=en のとき）
├── main.py           エントリポイント
├── lang.py           英語 / 日本語の切り替え
├── motions/          モーションデータ 39 種
├── scenes/           シーン（store）+ G1 ロボットモデル（g1）
├── robot_sim/        動作再生・歩行・経路探索
├── dialogue/         GPT-Realtime クライアント
├── plugin/           PICO VR 連携（--vr のときだけ読み込まれる）
└── RobotStoreVR.apk  PICO 用アプリ（4 章参照）
```

新しいシーンを作るには：`scenes/store/` をコピーして編集し、`prompt.txt` を
新しい内容に書き換えて `settings.txt` に `SCENE=<シーン名>` と書きます。
`config.py` の場所の説明文は `desc` が日本語、`desc_en` が英語です（`desc_en` を省くと `desc` が使われます）。

## 4.（オプション）PICO VR で体験する

ヘッドセットを被って、**お客様の視点で店内に立ち**、ロボットと会話できます。
声はヘッドセットのマイクで拾い、ロボットの声はヘッドセットから聞こえます。
手に持ったコントローラーの位置は、PC 側の画面にもそのまま映ります。

用意するもの：**PICO 4 / PICO 4 Ultra** と、PC と同じ Wi-Fi。

### 4-1. APK をインストール（初回だけ）

1. ヘッドセットで**開発者モード**を有効にする
   設定 → デバイス情報 →「ソフトウェアバージョン」を 7 回タップ →
   開発者オプション →「USB デバッグ」をオン
2. PC と USB ケーブルでつなぐ。ヘッドセット内に出る
   「USB デバッグを許可しますか」で**許可**を選ぶ
3. PC で次を実行（`adb` は Android Platform Tools に入っています。
   macOS なら `brew install android-platform-tools`）

   ```bash
   adb devices                       # 端末のシリアルが出れば接続 OK
   adb install -r RobotStoreVR.apk
   ```

### 4-2. 起動

**PC 側**（`--vr` を付けるだけ。付けなければ今までどおり）：

```bash
python main.py --vr                # macOS: mjpython main.py --vr
```

**ヘッドセット側**：ライブラリ → 左上の絞り込みで「**提供元不明のアプリ**」を選ぶ
→ **RobotStoreVR** を起動。

> 侧载したアプリは通常の一覧に出ません。ここでつまずく人が多いので注意。

**IP の入力は要りません。** PC と同じ Wi-Fi にいれば自動で見つけます
（クライアントが UDP ブロードキャストでサーバーを探します）。
初回起動時に PC のファイアウォールが確認を出したら「許可」を選んでください。

VR モードでは PC 画面の人形が消え、代わりにコントローラーが手の位置に表示されます。

会話の途中で割り込みたいときは `--barge-in` を付けます
（ヘッドセットは音が漏れにくいので、VR ではこちらが快適です）：

```bash
python main.py --vr --barge-in     # macOS: mjpython main.py --vr --barge-in
```

### 4-3. ロボットの声を PC からも出す

VR 中、ロボットの声は普通はヘッドセットからしか聞こえません。授業や実演で
**周りの人にも聞かせたい**ときは `settings.txt` に次を書きます
（ヘッドセット側の音はそのまま鳴ります）：

```
VR_SPEAKER=1
VR_SPEAKER_DEVICE=Jabra      # 省略すると OS の既定の出力先
```

デバイスは番号でも名前の一部でも指定できますが、**名前で書くことを勧めます**。
番号は機器を抜き差しするたびにずれるためです。一覧は `python main.py --list-audio`。

省略した場合は OS の既定の出力先に流れます（HDMI で繋いだモニターやテレビが
既定になっていることもあります）。起動時に実際の出力先が表示されるので確認してください：

```
[vr] ロボットの声を PC でも再生します: Jabra SPEAK 510 USB
```

HDMI など 24kHz を受け付けない出力先の場合は、そのデバイスの既定レートへ
自動で変換して再生します（`（48000Hz に変換して出力）` と表示されます）。
指定した名前が見つからないときは、選べる出力先の一覧を表示します。

> PC のスピーカーの音をヘッドセットのマイクが拾うと、`--barge-in` のときに
> ロボットが自分の声で止まることがあります。その場合は音量を下げてください。

### 4-4. VR がうまく動かないとき

- **ヘッドセットからサーバーが見つからない** → PC と PICO が同じネットワークか確認
  （PC が有線・PICO が Wi-Fi、ゲスト用ネットワーク、AP 隔離だとブロードキャストが届きません）。
  それでも駄目なら PC の IP を直接教えます（再ビルド不要）：

  ```bash
  adb shell "echo 192.168.1.10 > /sdcard/Android/data/com.demo.robotstorevr/files/server_ip.txt"
  ```

- **声が届かない** → ヘッドセットを被っていないとアプリが一時停止してマイクも止まります。
  通信を数字で確認したいときは `VR_STATS=5` を付けて起動すると、5 秒ごとに
  受信レート・マイク・遅延が表示されます。
- **ライブラリにアプリが出ない** → 「提供元不明のアプリ」で絞り込む（4-2 参照）

技術的な詳細（通信プロトコル、Unity プロジェクトの再ビルド）は
[plugin/README.md](plugin/README.md) にあります。

## 5. うまく動かないとき

- **macOS で窓が開かない** → `mjpython main.py` で起動する
- **ロボットが話の途中で止まる** → スピーカーの音をマイクが拾っています。ヘッドホンを使う
- **ロボットが動かずに「（会釈して）」「select_motion を呼び出します」などと動作を口で言う** →
  古いモデルで起きます。`settings.txt` に `MODEL=gpt-realtime-2.1-mini` と書く
- **ロボットが英語で話す** → `settings.txt` の `ROBOT_LANG=ja` を確認（起動時の 1 行目に使用中の言語が出ます）
- **API に接続できない** → ネットワークと OpenAI アカウントの Realtime API 権限・残高を確認
- **マイクが反応しない** → `python main.py --list-audio` で番号を調べ `--mic-device <番号>` で指定。macOS はマイク権限も確認

---

出典：シーン・モーションデータは `mobile-robot-dialogue-system`（MIT）、
G1 モデルは [MuJoCo Menagerie](https://github.com/google-deepmind/mujoco_menagerie)（BSD-3-Clause）、
音声対話は [OpenAI Realtime API](https://platform.openai.com/docs/guides/realtime)。
