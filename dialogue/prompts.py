"""システムプロンプトの読み込み。

プロンプト本文はプロジェクト直下のテキストファイル（ロボットの人格・環境・
ツアー手順・会話/動作/移動ルール）。学生はこのファイルだけを編集すればよい。

    日本語（ROBOT_LANG=ja）  prompt.txt
    英語  （ROBOT_LANG=en）  prompt_en.txt

txt 内の {motions} は動作一覧、{locations} は位置プリセット一覧に
自動で置き換えられる（一覧の説明文も同じ言語になる）。
"""
import os

import lang
from robot_sim.presets import motion_descriptions
from textfile import read_text

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROMPT_PATH = os.path.join(BASE_DIR, "prompt.txt")     # 日本語版（従来どおり）


def prompt_path():
    """現在の言語のプロンプトファイル。無ければ、あるほうの言語で代用する。"""
    code = lang.language()
    path = os.path.join(BASE_DIR, lang.PROMPT_FILES[code])
    if os.path.exists(path):
        return path
    for other, name in lang.PROMPT_FILES.items():
        alt = os.path.join(BASE_DIR, name)
        if other != code and os.path.exists(alt):
            print(lang.tr(
                f"⚠️  {lang.PROMPT_FILES[code]} が見つからないため、{name} を使います",
                f"⚠️  {lang.PROMPT_FILES[code]} not found; using {name} instead"))
            return alt
    return path     # どちらも無い: read_text が FileNotFoundError で知らせる


def build_system_prompt(locations):
    text = read_text(prompt_path()).strip()

    motion_lines = "\n".join(
        f"- {name}: {desc}" for name, desc in motion_descriptions().items())
    cell_label = lang.tr("グリッド座標", "grid cell")
    sep = lang.tr("、", ", ")
    location_lines = "\n".join(
        f"- {name}: {cell_label} {loc['cell']}{sep}{lang.desc(loc)}"
        for name, loc in locations.items()
    )
    return text.replace("{motions}", motion_lines).replace("{locations}", location_lines)
