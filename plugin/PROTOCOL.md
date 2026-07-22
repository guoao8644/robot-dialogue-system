# VR ブリッジ通信プロトコル（UDP）

PC（`main.py --vr`）と PICO（Unity クライアント）は **UDP 1 ソケット**で通信する。
既定ポートは `9101`（settings.txt の `VR_PORT` で変更可）。
プロトコルは aquarium-vr-guide で実績のある方式を踏襲している。

```
PICO (Unity StoreVrClient) ── UDP :9101 ── main.py --vr (plugin/vr_server.py)
```

## 自動発見（IP 入力不要）

クライアントは起動後、入力 JSON を**ブロードキャスト**（255.255.255.255 と /24
directed broadcast）で送り続ける。サーバーは受信元アドレスへ WorldState を
返し、クライアントは「実ユニキャスト元から WorldState が届いた」時点で
そのアドレスをサーバーとしてロックする。3 秒間ストリームが途切れると
再発見に戻る（サーバー再起動をまたいで自己回復）。

## クライアント → サーバー

### 1. VR 入力（JSON、約 60Hz）

```json
{ "device": "pico", "present": 1, "ready": 1,
  "head": { "pos": [mj_x, mj_y, mj_z], "yaw": rad } }
```

- `pos` は **MuJoCo 座標**（Unity からは `[u.x, u.z, u.y]`）
- `yaw` は mj ワールド Z 軸まわりの向き = `atan2(f.z, f.x)`（Unity の水平前方 f）
- サーバーはこれを user model（mocap ボディ）へ反映する

### 2. マイク音声（バイナリ）

```
[0xA1][srcLen u8][srcId utf8][seq u16 LE][nSamp u16 LE][int16 PCM LE @22050]
```

512 サンプル/フレーム。無音は送られない（クライアント側 VAD ゲート）。
サーバーで 24kHz にリサンプルして GPT-Realtime へ渡す。

## サーバー → クライアント

### 1. WorldState（JSON、50Hz、ユニキャスト）

```json
{ "t": 12.3,
  "bodies": [ {"n": "g1_pelvis", "p": [x,y,z], "q": [w,x,y,z]}, ... ],
  "clients": [], "you": "user" }
```

- `p` は MuJoCo ワールド座標の絶対位置
- `q` は **qpos0 の rest 姿勢からの世界回転デルタ**。クライアントは
  `CoordConvert.Quat(q) * bindRotation` を Transform に置くだけ
  （g1.glb は qpos0 で焼かれているため、この基準でなければならない）
- `you` はマイクフレームの srcId に使われる

### 2. ロボット音声（バイナリ、マイクと同形式）

```
[0xA1][5]["robot"][seq u16][512 u16][int16 PCM @22050]
```

GPT の 24kHz 音声をサーバーで 22.05kHz にリサンプルして送る。クライアントは
VoiceStreamer がジッタバッファ + seq 去重でロボット頭部から空間再生する。

## 座標系の変換（MuJoCo ↔ Unity）

| | MuJoCo (右手系, Z-up) | Unity (左手系, Y-up) |
|---|---|---|
| 位置 mj→Unity | (x, y, z) | (x, z, y) |
| 位置 Unity→mj | (x, y, z) | (x, z, y)（同じ入替え） |
| クォータニオン mj→Unity | (w, x, y, z) | `new Quaternion(-x, -z, -y, w)` |

実装は `PicoStoreClient/Assets/Scripts/CoordConvert.cs`。

## 実装メモ

- ロボット発話中はサーバー側でマイク入力を破棄（エコーゲート、従来どおり）
- ユーザーが話し始めるとロボット音声キューはサーバー側でクリアされる。
  クライアントは受信済みバッファ（数百 ms）を再生し切るだけ
- WorldState は毎回絶対量なので、パケットロスは次のフレームで自己修復する
