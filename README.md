# G1 ロボット音声対話システム（教育用）

MuJoCo シミュレーション + OpenAI GPT-Realtime による音声対話ロボットの教育プログラムです。
マイクに話しかけると、GPT が function calling でシーン内の G1 ヒューマノイドを制御します
（プリセット動作 24 種・プリセット位置への移動・前進/旋回などの相対移動）。

```
ユーザー音声 → GPT-Realtime → function calling → RobotController → MuJoCo シミュレーション
```

シーンは 2 つ付属：**store**（お店・接客）と **aquarium**（水族館・ガイド）。
macOS / Windows 両対応。GPU・ROS は不要です。

---

## 1. インストール

必要なもの：Python 3.10–3.12 / マイクとヘッドホン / OpenAI API キー

```bash
cd robot-dialogue-system

# ① 仮想環境 (.venv) を作成して有効化
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

# ② 依存パッケージをインストール
pip install -r requirements.txt

# ③ 設定ファイル (.env) を作成
cp .env.example .env               # Windows: copy .env.example .env
```

`.env` が唯一の設定ファイルです。エディタで開いて記入します：

```
OPENAI_API_KEY=sk-xxxxxxxx     # 自分の API キー（必須）
SCENE=store                    # シーン: store / aquarium
VOICE=marin                    # ロボットの声: marin / cedar / alloy など
```

> `.env` は `.gitignore` に含まれているので、GitHub にキーが上がることはありません。

---

## 2. 実行

```bash
mjpython main.py        # macOS（必ず mjpython。通常の python では窓が開きません）
python main.py          # Windows
```

`run_mac.sh` / `run_windows.bat` をダブルクリックしても起動できます（.venv を自動使用）。

MuJoCo ウィンドウが開き、ターミナルに `🎤 話しかけてください` と出たら話すだけです：

| 話しかけ例 | ロボットの反応 |
|------|------|
| こんにちは | 手を振って音声で返答 |
| 案内して | 各スポットを歩いて回りながら音声で紹介（ツアー） |
| レジまで案内して（store） | 「こちらへどうぞ」と言って歩いて案内 |
| 大水槽を見せて（aquarium） | 大水槽まで歩いてサンゴ礁を紹介 |
| 3歩前に進んで／左に曲がって／止まって | その通りに移動 |

ロボットの発話が終わってから話しかけてください（発話中のマイクは自動で一時停止。
ヘッドホン使用時は `--barge-in` で声の割り込みも可能）。
初回は macOS のマイク権限を許可してください。

### ウィンドウ内の操作

| キー | 動作 |
|------|------|
| `Z` | 視点切り替え（フリー → 各カメラ → ロボット視点 → お客様視点 → …） |
| `↑` / `↓` | 人間モデル（お客様）を前進 / 後退 |
| `←` / `→` | 人間モデルを左 / 右に旋回 |
| マウス | ドラッグ = 回転、右ドラッグ = 平行移動、ホイール = ズーム |
| `Tab` | 設定パネルの表示/非表示 |

### テキストモード（API キー・マイク不要。デモやデバッグに）

```bash
mjpython main.py --text        # Windows: python main.py --text
```

`m wave`（動作） / `go register`（移動） / `w 3` `a 1`（前進・旋回） /
`stop` / `st`（状態） / `list`（一覧） / `q`（終了）

### 主なコマンドライン引数

```
--text            テキストモード        --scene aquarium   シーン指定（.env より優先）
--voice cedar     ボイス指定            --barge-in         発話中の音声割り込みを許可
--list-audio      オーディオデバイス一覧  --mic-device N     マイク指定
```

---

## 3. シーンとプリセット

### シーン切り替え

`.env` の `SCENE=` を書き換えて再起動するだけです（または `--scene <名前>`）。

**store（お店）** — 4m×10m の店内。商品棚（飲み物・食品／日用品）、
セールコーナー、商談テーブル、レジ。移動先 3 箇所：

| 名前 | 説明 |
|------|------|
| entrance | 入口／初期位置 |
| shelf | 商品棚の前（飲み物・食品） |
| register | レジカウンターの前 |

**aquarium（水族館）** — 8m×6m のホール。水槽 2 つ。移動先 3 箇所：

| 名前 | 説明 |
|------|------|
| entrance | 入口／初期位置 |
| big_tank | 大水槽（サンゴ礁）の前 |
| small_tank | 小水槽（熱帯魚）の前 |

### 動作プリセット（24 種・全シーン共通）

wave（挨拶）/ bow_slight・bow_45・bow_deep（お辞儀）/ nod・deep_nod（うなずき）/
thumbs_up・double_thumbs_up / clap（拍手）/ banzai / fist_pump / welcome_arms（歓迎）/
present_with_both_hands（提示）/ beckon(手招き) / halt（お待ちください）/ shrug /
point_forward・point_left・point_right・point_up（指差し）/ hand_on_chest / salute（敬礼）/
wave_off（否定）/ lean_forward_interest（傾聴）

`motions/` には全 39 種のデータがあり、`robot_sim/presets.py` に 1 行追加すれば残りも有効化できます。

---

## 4. カスタマイズ（授業の課題はここ）

```
robot-dialogue-system/
├── prompts/                 # ★★ プロンプト（テキストファイル。まずここを編集）
│   ├── store.txt            #   store シーンの人格・環境・ツアー手順
│   ├── aquarium.txt         #   aquarium シーンの人格・環境・ツアー手順
│   └── rules.txt            #   全シーン共通ルール（話し方・動作・移動）
├── main.py                  # エントリポイント
├── motions/                 # モーションデータ 39 種（全シーン共通）
├── scenes/
│   ├── g1/                  # G1 ロボットモデル（全シーン共通）
│   ├── store/               # scene.xml（環境）+ config.py（位置・グリッド）
│   └── aquarium/            # 同上
├── robot_sim/               # 動作再生・歩行・経路探索（presets.py = 動作一覧）
└── dialogue/                # GPT-Realtime クライアント
```

- **ロボットの性格・話し方・ツアーを変える** → `prompts/<シーン名>.txt` を編集して再起動。
  `{locations}` と `{motions}` の部分には一覧が自動で挿入されます。
- **動作の使い方のルールを変える** → `prompts/rules.txt`
- **移動先を増やす** → `scenes/<シーン名>/config.py` の `LOCATIONS`
- **動作を増やす** → `robot_sim/presets.py` の `MOTIONS`
- **新しいシーンを作る** → `scenes/store/` をコピーして scene.xml / config.py を編集し、
  `prompts/<新シーン名>.txt` を作って `.env` の `SCENE=` に設定

---

## 5. FAQ

**Q: `launch_passive requires ... mjpython` エラー（macOS）**
A: Mac では `mjpython main.py` で起動してください。

**Q: ロボットが文の途中で発話をやめてしまう／自分の声に反応する**
A: スピーカーの音がマイクに回り込むのが原因。デフォルトで発話中のマイクは
一時停止するため通常は起きません。割り込みたい場合のみ `--barge-in`。

**Q: Realtime API に接続できない**
A: ネットワーク／プロキシ、アカウントの Realtime API 権限と残高を確認。
旧モデルなら `--model gpt-4o-realtime-preview --voice alloy`。

**Q: マイク／スピーカーが反応しない**
A: `python main.py --list-audio` で番号を確認し `--mic-device <番号>` で指定。
macOS はマイク権限も確認。

---

## 出典
- 店舗シーン・モーションデータ・インタラクション設計：`mobile-robot-dialogue-system`（MIT）
- 水族館シーンのレイアウト：`aquarium-vr-guide` プロジェクト
- G1 モデル：[MuJoCo Menagerie](https://github.com/google-deepmind/mujoco_menagerie)（BSD-3-Clause）
- 音声対話：[OpenAI Realtime API](https://platform.openai.com/docs/guides/realtime)
