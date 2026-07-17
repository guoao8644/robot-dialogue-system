"""システムプロンプトの組み立て（プロンプト本文は prompts/ フォルダの txt）。

- prompts/<シーン名>.txt : シーン固有（人格・環境・ツアー手順）。★学生が主に編集する
- prompts/rules.txt      : 全シーン共通ルール（会話・動作・移動）

txt 内の {motions} は動作一覧、{locations} は位置プリセット一覧に自動で
置き換えられる。最終プロンプト = <シーン名>.txt + rules.txt。
"""
import os

from robot_sim.presets import MOTIONS

PROMPTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "prompts")


def build_system_prompt(scene_name, locations):
    scene_path = os.path.join(PROMPTS_DIR, f"{scene_name}.txt")
    rules_path = os.path.join(PROMPTS_DIR, "rules.txt")
    if not os.path.exists(scene_path):
        raise FileNotFoundError(
            f"プロンプトファイルがありません: prompts/{scene_name}.txt "
            "（シーンごとに 1 つ必要です）")
    with open(scene_path, encoding="utf-8") as f:
        scene_text = f.read().strip()
    with open(rules_path, encoding="utf-8") as f:
        rules_text = f.read().strip()

    motion_lines = "\n".join(f"- {name}: {desc}" for name, desc in MOTIONS.items())
    location_lines = "\n".join(
        f"- {name}: グリッド座標 {loc['cell']}、{loc['desc']}"
        for name, loc in locations.items()
    )
    text = scene_text + "\n\n" + rules_text
    return text.replace("{motions}", motion_lines).replace("{locations}", location_lines)
