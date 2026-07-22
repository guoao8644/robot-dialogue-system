# VR ブリッジ通信プロトコル

PC（本体プログラム）と PICO（Unity クライアント）は **WebSocket 1 本**で通信する。
既定ポートは `8765`（settings.txt の `VR_PORT` で変更可）。

```
PICO (Unity)  ── ws://<PCのIP>:8765 ──  main.py --vr (plugin/vr_server.py)
```

テキストフレーム = JSON、バイナリフレーム = 音声 PCM（先頭 1 バイトが種別）。

## サーバー → クライアント

### 1. 接続直後: シーン情報（1 回）

```json
{ "type": "scene",
  "geoms": [ {"name": "wall_back", "type": "box",
              "pos": [x,y,z], "quat": [w,x,y,z],
              "size": [hx,hy,hz], "rgba": [r,g,b,a]}, ... ],
  "robot_bodies": ["pelvis", "torso_link", ...],
  "pcm_rate": 24000 }
```

- `size` は MuJoCo の**半径・半寸法**（box は half-extents。Unity の Cube scale は 2 倍にする）
- 静的シーンは事前に `python plugin/export_scene.py` で同じ内容を JSON 出力し、
  Unity 側でビルド時に生成しておいてもよい（接続時の scene は検証用）

### 2. 30Hz: ロボット全リンクのワールド位姿

```json
{ "type": "robot",
  "bodies": [ {"n": "pelvis", "p": [x,y,z], "q": [w,x,y,z]}, ... ] }
```

Unity 側は**名前が一致するオブジェクトの Transform を置くだけ**。
関節角の計算・IK は一切不要（歩行・お辞儀などすべてこの位姿に含まれる）。

### 3. 随時（バイナリ）: ロボット音声

```
[0x02][pcm16 mono 24kHz little-endian ...]
```

ロボットの頭（`torso_link` 付近）に置いた AudioSource で再生すると
空間音声になる。届いた順に連結してストリーミング再生する。

## クライアント → サーバー

### 1. 20Hz 程度: ユーザー位姿

```json
{ "type": "pose", "x": 1.5, "y": 0.0, "yaw": 3.14 }
```

- ヘッドセットの位置 + スティック移動を **Unity 側で合成した結果**
  （= 仮想空間内でユーザーが立っている場所）を送る
- `yaw` はワールド Z 軸まわりの向き（rad）。MuJoCo 側の user model
  （mocap ボディ）にそのまま反映される

### 2. 随時（バイナリ）: マイク音声

```
[0x01][pcm16 mono 24kHz little-endian ...]
```

50ms（1200 サンプル = 2400 バイト）単位程度で送る。
サーバーはそのまま GPT-Realtime へ転送する。

## 座標系の変換（MuJoCo → Unity）

| | MuJoCo (右手系, Z-up) | Unity (左手系, Y-up) |
|---|---|---|
| 位置 | (x, y, z) | (x, z, y) ※ y と z を入れ替え |
| クォータニオン | (w, x, y, z) | `new Quaternion(-x, -z, -y, w)` |

（他の変換規約でもよいが、位置と回転で同じ規約を使うこと）

## 実装メモ

- ロボット発話中はサーバー側でマイク入力を破棄する（エコー対策）。
  クライアントは常時マイクを送ってよい
- ユーザーが話し始めるとロボット音声はサーバー側でキャンセルされる。
  クライアントは受信済みバッファを再生し切るだけでよい（数百 ms 残る程度）
- 切断 → 再接続すると scene から再送される。状態はサーバーが持つので
  クライアントは stateless でよい
