"""小さな水族館シーンの設定。

ホール（約 8m × 6m）に水槽が 2 つ：大水槽（サンゴ礁）と小水槽（熱帯魚）。
ロボットは原点からスタートし、入口 ↔ 大水槽 ↔ 小水槽 の間を移動する。
プロンプト本文は prompts/aquarium.txt。
"""

# ── ナビゲーショングリッド（1m 間隔。水槽は y=3 付近なのでグリッド外） ──
GRID_CELLS = {(x, y) for x in range(-3, 4) for y in range(-1, 3)}

# ── 位置プリセット（3 箇所だけのシンプル構成） ──
# yaw_deg はワールド yaw（90 = +y = 水槽側、-90 = 入口のお客様側）。
LOCATIONS = {
    "entrance": {
        "cell": (0, 0), "yaw_deg": -90,
        "desc": "入口／初期位置、お客様の方を向く",
    },
    "big_tank": {
        "cell": (-2, 1), "yaw_deg": 90,
        "desc": "大水槽（サンゴ礁）の前",
    },
    "small_tank": {
        "cell": (2, 1), "yaw_deg": 90,
        "desc": "小水槽（熱帯魚）の前",
    },
}

# ── ロボットの初期位置 (x, y, yaw_deg) ──
START = (0.0, 0.0, -90)

# ── 相対移動 (walk_command) の可動範囲 ──
WALK_BOUNDS = ((-3.5, 3.5), (-1.3, 2.2))

# ── 人間モデル（矢印キー操作）の可動範囲 ──
USER_BOUNDS = ((-3.8, 3.8), (-1.5, 2.4))

# ── 起動時のフリーカメラ (lookat, distance, azimuth, elevation) ──
FREE_CAM = ([0.0, 1.2, 1.0], 8.0, -90, -26)
