"""システムプロンプトの読み込み。

プロンプト本文は prompts/<シーン名>.txt（1 シーン = 1 ファイル）。
ロボットの人格・環境・ツアー手順・会話/動作/移動ルールがすべて入っており、
学生はこのファイルだけを編集すればよい。

txt 内の {motions} は動作一覧、{locations} は位置プリセット一覧に
自動で置き換えられる。
"""
import os

from robot_sim.presets import MOTIONS

PROMPTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "prompts")


def build_system_prompt(scene_name, locations):
    path = os.path.join(PROMPTS_DIR, f"{scene_name}.txt")
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"プロンプトファイルがありません: prompts/{scene_name}.txt "
            "（シーンごとに 1 つ必要です）")
    with open(path, encoding="utf-8") as f:
        text = f.read().strip()

    motion_lines = "\n".join(f"- {name}: {desc}" for name, desc in MOTIONS.items())
    location_lines = "\n".join(
        f"- {name}: グリッド座標 {loc['cell']}、{loc['desc']}"
        for name, loc in locations.items()
    )
    return text.replace("{motions}", motion_lines).replace("{locations}", location_lines)
