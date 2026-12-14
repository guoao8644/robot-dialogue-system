"""店舗シーンの設定。

シーンごとに必要なもの（新しいシーンを作るときはこのフォルダをコピー）:
  scenes/<名前>/scene.xml  — MuJoCo シーン（<include file="../g1/g1.xml"/> でロボット読込）
  scenes/<名前>/config.py  — このファイル（GRID_CELLS / LOCATIONS / WALK_BOUNDS）

ロボットの人格・環境・会話ルールはトップレベルの prompt.txt（全シーン共通）★編集はここ
使用するシーンは settings.txt の SCENE=<フォルダ名> で切り替える。
"""

# ── ナビゲーショングリッド ──
# 有効セル: x in {-1, 0, 1}, y in {0..6}。(1, 1) はパーティションで通行不可。
GRID_CELLS = {(x, y) for x in (-1, 0, 1) for y in range(7)} - {(1, 1)}

# ── 位置プリセット ──
# yaw_deg: 到着時にロボットが向くワールド yaw
# （0 = +x 方向 = 入口のお客様側、90 = +y 方向 = 店の奥側）。
# desc    : 日本語の説明文（ROBOT_LANG=ja のときに GPT へ渡す）
# desc_en : 英語の説明文（ROBOT_LANG=en のとき。省略すると desc が使われる）
LOCATIONS = {
    "entrance": {
        "cell": (0, 0), "yaw_deg": 0,
        "desc": "入口／初期位置。お客様が最初に立つ場所で、ここから見える範囲が売上を左右する",
        "desc_en": "Entrance / starting position. Customers first stand here, and what they can see from here drives sales",
    },
    "front_display": {
        "cell": (1, 0), "yaw_deg": 0,
        "desc": "入口脇の平台。店内で最も目に留まる一等地だが、置きすぎると通路が狭くなる",
        "desc_en": "Display table beside the entrance. The most eye-catching prime spot in the shop, but overloading it narrows the aisle",
    },
    "shelf": {
        "cell": (1, 3), "yaw_deg": 0,
        "desc": "商品棚の前（飲み物・食品コーナー）。入口から正面に見える売れ筋の棚",
        "desc_en": "In front of the product shelf (drinks and food). The best-selling shelf, visible straight ahead from the entrance",
    },
    "register": {
        "cell": (1, 6), "yaw_deg": 90,
        "desc": "レジカウンターの前。会計待ちの滞在が長くついで買いが起きるが、置きすぎると会計が滞る",
        "desc_en": "In front of the checkout counter. Customers wait here for a while so impulse buys happen, but too much stock slows down checkout",
    },
    "back_corner": {
        "cell": (-1, 6), "yaw_deg": 270,
        "desc": "店の奥の隅。入口からは死角で、探しに来た人以外には見つけてもらえない",
        "desc_en": "Back corner of the shop. A blind spot from the entrance: only people who come looking will find anything here",
    },
}

# ── 相対移動 (walk_command) の可動範囲 ──
WALK_BOUNDS = ((-1.3, 1.3), (-0.6, 6.5))
