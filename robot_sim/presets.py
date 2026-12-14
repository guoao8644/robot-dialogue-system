"""動作プリセット定義（全シーン共通）。

motions/ に収録されている 39 動作をすべて登録してある。
GPT はここに書かれた**名前と説明文だけ**を見て動作を選ぶので、
説明文の書き方がそのまま選択の精度になる。

    "shrug": "肩をすくめる"                     → いつ使うか分からない
    "shrug": "肩をすくめる（困った・言いにくい）" → その場面で選ばれる

どの動作をどの場面で使うかは prompt.txt の「動作ルール」に書く。
通常このファイルを編集する必要はないが、説明文を調整して
選ばれ方を変えることはできる。

位置プリセットとナビゲーショングリッドはシーンごとに異なるため、
scenes/<シーン名>/config.py で定義する。
"""

# ── 動作プリセット（motions/ の 39 動作すべて） ──
# name -> 短い説明（GPT が動作を選ぶ際のヒントになる）
# 名前は motions/<name>/ のディレクトリ名と一致させること。
MOTIONS = {
    # ── 挨拶・礼儀 ──
    "wave":                    "手を振って挨拶",
    "bow_slight":              "軽いお辞儀（15度、会釈・恐縮）",
    "bow_45":                  "お辞儀（45度、丁寧な挨拶）",
    "bow_deep":                "深いお辞儀（丁重な感謝・謝罪）",
    "bow_apology":             "謝罪のお辞儀（申し訳ありません・申し上げにくいのですが）",
    "hands_together_apology":  "手を合わせて頼む（何卒・お願いします）",
    "namaste":                 "胸の前で合掌（敬意・お詫び）",
    "salute":                  "敬礼（かしこまりました）",
    "hand_on_chest":           "右手を胸に当てる（自己紹介・誠意・恐縮）",
    "handshake_offer":         "握手を求める（はじめまして・よろしく）",
    "welcome_arms":            "両腕を斜め前に開いて歓迎（いらっしゃいませ）",

    # ── 同意・相づち ──
    "nod":                     "うなずき（同意・なるほど）",
    "deep_nod":                "大きなうなずき（強い同意・承知しました）",
    "lean_forward_interest":   "前傾して興味を示す（傾聴・話を聞く姿勢）",
    "thumbs_up":               "右手でサムズアップ（いいね）",
    "double_thumbs_up":        "両手でサムズアップ（最高です）",
    "clap":                    "拍手（称賛・良い案ですね）",

    # ── 感情・反応 ──
    "banzai":                  "両手を上げて万歳（お祝い・大喜び）",
    "fist_pump":               "ガッツポーズ（やった・応援）",
    "shrug":                   "肩をすくめる（わからない・困った・言いにくい）",
    "lean_back_surprised":     "のけぞって驚く（それは思いつきませんでした）",
    "arms_akimbo":             "腰に手を当てる（考え込む・弱ったな）",
    "cross_arms_x":            "腕を X に組む（できません・お断り・危険です）",
    "wave_off":                "手を横に振って否定（いいえ・違います）",

    # ── 提案・説明 ──
    "present_with_both_hands": "両手のひらを上に丁寧に提示（ご提案・こちらをご覧ください）",
    "arms_open":               "両腕を広げて示す（全体を見渡すと・広く考えると）",
    "beckon":                  "手招き（こちらへどうぞ）",
    "this_way_left":           "左側へ誘導・左側を示す（こちらはいかがでしょう）",
    "this_way_right":          "右側へ誘導・右側を示す（こちらはいかがでしょう）",
    "halt":                    "手のひらを前に出す（少々お待ちください・一旦止めましょう）",
    "at_ease":                 "休めの姿勢（落ち着いて・力を抜いて）",
    "idle":                    "特に動作をせず自然に立つ（動作を付けたくないとき）",

    # ── 指差し ──
    "point_forward":           "前方を指差す",
    "point_left":              "左を指差す",
    "point_right":             "右を指差す",
    "point_up":                "上を指差す（棚の上・高い位置）",
    "point_down":              "下を指差す（足元・この場所）",
    "point_to_self":           "自分を指差す（私が・私の見た限りでは）",
    "point_back_over_shoulder": "肩越しに後ろを指差す（あちらの奥・後方）",
}

# ── 英語の説明文（ROBOT_LANG=en のときに GPT へ渡す） ──
# 動作名は上の MOTIONS と必ず同じにすること（ずれると起動時にエラーで知らせる）。
MOTIONS_EN = {
    # ── greetings & courtesy ──
    "wave":                    "Wave a hand in greeting",
    "bow_slight":              "Slight bow (15°; a nod of acknowledgement, feeling humbled)",
    "bow_45":                  "Bow (45°; a polite greeting)",
    "bow_deep":                "Deep bow (profound thanks or apology)",
    "bow_apology":             "Apologetic bow (\"I'm very sorry\", \"This is hard to say, but…\")",
    "hands_together_apology":  "Press both hands together to plead (\"Please, I'm asking you\")",
    "namaste":                 "Palms together in front of the chest (respect, apology)",
    "salute":                  "Salute (\"Understood, right away\")",
    "hand_on_chest":           "Right hand on the chest (introducing yourself, sincerity, feeling humbled)",
    "handshake_offer":         "Offer a handshake (\"Nice to meet you\")",
    "welcome_arms":            "Open both arms diagonally forward in welcome (\"Welcome!\")",

    # ── agreement & listening ──
    "nod":                     "Nod (agreement, \"I see\")",
    "deep_nod":                "Big nod (strong agreement, \"Certainly\")",
    "lean_forward_interest":   "Lean forward with interest (listening attentively)",
    "thumbs_up":               "Thumbs up with the right hand (\"Nice\")",
    "double_thumbs_up":        "Thumbs up with both hands (\"Excellent!\")",
    "clap":                    "Applause (praise, \"That's a good idea\")",

    # ── emotions & reactions ──
    "banzai":                  "Raise both arms in a cheer (celebration, delight)",
    "fist_pump":               "Fist pump (\"Yes!\", cheering someone on)",
    "shrug":                   "Shrug (not sure, troubled, something awkward to say)",
    "lean_back_surprised":     "Lean back in surprise (\"I hadn't thought of that\")",
    "arms_akimbo":             "Hands on hips (thinking it over, \"this is tricky\")",
    "cross_arms_x":            "Cross the arms in an X (\"We can't\", refusal, \"That's dangerous\")",
    "wave_off":                "Wave a hand side to side to say no (\"No\", \"That's not it\")",

    # ── proposing & explaining ──
    "present_with_both_hands": "Present politely with both palms up (a proposal, \"Please have a look at this\")",
    "arms_open":               "Spread both arms wide (looking at the whole picture, thinking broadly)",
    "beckon":                  "Beckon (\"This way, please\")",
    "this_way_left":           "Guide or gesture to the left (\"How about over here?\")",
    "this_way_right":          "Guide or gesture to the right (\"How about over here?\")",
    "halt":                    "Hold a palm out in front (\"One moment, please\", \"Let's pause there\")",
    "at_ease":                 "At-ease stance (calm, relaxed)",
    "idle":                    "Stand naturally without any gesture (when no gesture is wanted)",

    # ── pointing ──
    "point_forward":           "Point straight ahead",
    "point_left":              "Point to the left",
    "point_right":             "Point to the right",
    "point_up":                "Point up (top of a shelf, somewhere high)",
    "point_down":              "Point down (at your feet, \"right here\")",
    "point_to_self":           "Point to yourself (\"I…\", \"From what I've seen…\")",
    "point_back_over_shoulder": "Point back over the shoulder (\"back there\", behind you)",
}

assert MOTIONS_EN.keys() == MOTIONS.keys(), (
    "robot_sim/presets.py: MOTIONS と MOTIONS_EN の動作名が一致していません: "
    f"{sorted(MOTIONS.keys() ^ MOTIONS_EN.keys())}")


def motion_descriptions():
    """現在の言語（lang.py）の {動作名: 説明文} を返す。"""
    from lang import language

    return MOTIONS_EN if language() == "en" else MOTIONS
