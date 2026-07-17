"""店舗シーンの設定。

シーンごとに必要なもの（新しいシーンを作るときはこのフォルダをコピー）:
  scenes/<名前>/scene.xml  — MuJoCo シーン（<include file="../g1/g1.xml"/> でロボット読込）
  scenes/<名前>/config.py  — このファイル（GRID_CELLS / LOCATIONS / WALK_BOUNDS）
  prompts/<名前>.txt       — シーン固有プロンプト（人格・環境・ツアー手順）★編集はここ

使用するシーンは .env の SCENE=<フォルダ名> で切り替える。
"""

# ── ナビゲーショングリッド ──
# 有効セル: x in {-1, 0, 1}, y in {0..6}。(1, 1) はパーティションで通行不可。
GRID_CELLS = {(x, y) for x in (-1, 0, 1) for y in range(7)} - {(1, 1)}

# ── 位置プリセット ──
# yaw_deg: 到着時にロボットが向くワールド yaw
# （0 = +x 方向 = 入口のお客様側、90 = +y 方向 = 店の奥側）。
LOCATIONS = {
    "entrance": {
        "cell": (-1, 0), "yaw_deg": 0,
        "desc": "入口／初期位置、お客様の方を向く",
    },
    "shelf": {
        "cell": (1, 3), "yaw_deg": 0,
        "desc": "商品棚の前（飲み物・食品コーナー）",
    },
    "register": {
        "cell": (1, 6), "yaw_deg": 90,
        "desc": "レジカウンターの前",
    },
}

# ── ロボットの初期位置 (x, y, yaw_deg) ──
# お客様(1.5, 0)から 2.5m 離す（user_eye 視点で全身が見える距離）
START = (-1.0, 0.0, 0)

# ── 相対移動 (walk_command) の可動範囲 ──
WALK_BOUNDS = ((-1.3, 1.3), (-0.6, 6.5))
