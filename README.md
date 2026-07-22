# G1 ロボット音声対話システム

MuJoCo 上の Unitree G1 ロボットと、GPT-Realtime で音声対話するプログラムです。
マイクに話しかけると、GPT がロボットの**動作**（24 種）と**移動**（店内 3 箇所）を制御します。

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
VOICE=marin
```

> `settings.txt` は git に上がらないので、キーを書いても安全です。

## 2. 実行

```bash
python main.py         # Windows（macOS: mjpython main.py）
```

> インストール①の仮想環境を有効化したターミナルで実行してください。
> ダブルクリックで起動したい場合は `run_windows.bat` / `run_mac.sh` も使えます（.venv を自動使用）。

ウィンドウが開いて `🎤 話しかけてください` と出たら、マイクに話すだけ：

- 「こんにちは」 → 手を振って挨拶
- 「**案内して**」 → 商品棚 → レジ → 入口の順に歩いて案内（ツアー）
- 「レジはどこ？」「3歩前に進んで」「止まって」 なども OK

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

## 3. カスタマイズ

| 変えたいもの | 編集するファイル |
|------|------|
| ロボットの役割・お店の設定・ツアー・会話ルール | **`prompt.txt`** |
| 使う動作の種類（39 種から選ぶ） | `robot_sim/presets.py` |
| 移動できる場所 | `scenes/store/config.py` |
| 店内の環境（棚・商品など） | `scenes/store/scene.xml` |

プロンプトは普通のテキストファイルです。編集して保存 → 再起動するだけで反映されます。
`{motions}` と `{locations}` の部分には一覧が自動で挿入されます。

```
robot-dialogue-system/
├── prompt.txt      ★ ロボットの人格・ルール（まずここを編集）
├── main.py           エントリポイント
├── motions/          モーションデータ 39 種
├── scenes/           シーン（store）+ G1 ロボットモデル（g1）
├── robot_sim/        動作再生・歩行・経路探索
├── dialogue/         GPT-Realtime クライアント
└── plugin/           PICO VR 連携（任意。plugin/README.md 参照）
```

**PICO VR で遊ぶ**：`python main.py --vr` で VR ブリッジが起動し、PICO 内の
Unity クライアントからお客様視点で会話・移動できます。詳細は [plugin/README.md](plugin/README.md)。

新しいシーンを作るには：`scenes/store/` をコピーして編集し、`prompt.txt` を
新しい内容に書き換えて `settings.txt` に `SCENE=<シーン名>` と書きます。

## 4. うまく動かないとき

- **macOS で窓が開かない** → `mjpython main.py` で起動する
- **ロボットが話の途中で止まる** → スピーカーの音をマイクが拾っています。ヘッドホンを使う
- **API に接続できない** → ネットワークと OpenAI アカウントの Realtime API 権限・残高を確認
- **マイクが反応しない** → `python main.py --list-audio` で番号を調べ `--mic-device <番号>` で指定。macOS はマイク権限も確認

---

出典：シーン・モーションデータは `mobile-robot-dialogue-system`（MIT）、
G1 モデルは [MuJoCo Menagerie](https://github.com/google-deepmind/mujoco_menagerie)（BSD-3-Clause）、
音声対話は [OpenAI Realtime API](https://platform.openai.com/docs/guides/realtime)。
