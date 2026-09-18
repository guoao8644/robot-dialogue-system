"""システムプロンプトの読み込み。

プロンプト本文はプロジェクト直下の prompt.txt（ロボットの人格・環境・
ツアー手順・会話/動作/移動ルール）。学生はこのファイルだけを編集すればよい。

txt 内の {motions} は動作一覧、{locations} は位置プリセット一覧に
自動で置き換えられる。
"""
import os

from robot_sim.presets import MOTIONS
from textfile import read_text

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROMPT_PATH = os.path.join(BASE_DIR, "prompt.txt")


def build_system_prompt(locations):
    text = read_text(PROMPT_PATH).strip()

    motion_lines = "\n".join(f"- {name}: {desc}" for name, desc in MOTIONS.items())
    location_lines = "\n".join(
        f"- {name}: グリッド座標 {loc['cell']}、{loc['desc']}"
        for name, loc in locations.items()
    )
    return text.replace("{motions}", motion_lines).replace("{locations}", location_lines)
