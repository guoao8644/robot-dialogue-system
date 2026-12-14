"""対話と画面表示の言語切り替え（英語 / 日本語）。
Language switch for the dialogue and the console output (English / Japanese).

切り替え方（上にあるものが優先）:
  1. 起動オプション   mjpython main.py --lang ja
  2. settings.txt     ROBOT_LANG=ja
  3. どちらも無ければ英語（DEFAULT）

言語によって変わるもの:
  - システムプロンプト   en: prompt_en.txt / ja: prompt.txt
  - 動作と場所の説明文   robot_sim/presets.py の MOTIONS_EN / MOTIONS、
                         scenes/<シーン>/config.py の desc_en / desc
  - GPT に渡すツール定義・ツールの実行結果・音声認識の言語
  - ターミナルに表示されるメッセージ

設定キーを LANG や LANGUAGE にしていないのは、どちらも OS が使う環境変数だから
（LANG=ja_JP.UTF-8 など）。このプログラムは settings.txt より環境変数を優先する
ので、同じ名前にすると settings.txt の指定が黙って無視されてしまう。
"""
import os

DEFAULT = "en"
ENV_KEY = "ROBOT_LANG"

NAMES = {"en": "English", "ja": "日本語"}
# 言語ごとのプロンプトファイル（プロジェクト直下）
PROMPT_FILES = {"en": "prompt_en.txt", "ja": "prompt.txt"}

_ALIASES = {
    "en": "en", "eng": "en", "english": "en", "英語": "en",
    "ja": "ja", "jp": "ja", "jpn": "ja", "japanese": "ja", "日本語": "ja",
}


def normalize(value):
    """'EN' / 'Japanese' / 'jp' などを 'en' / 'ja' にそろえる。分からなければ None。"""
    return _ALIASES.get(str(value or "").strip().lower())


def language():
    """現在の言語コード（'en' または 'ja'）。未設定・不明な値なら DEFAULT。"""
    return normalize(os.environ.get(ENV_KEY)) or DEFAULT


def set_language(value):
    """言語を切り替える（--lang 用）。不明な値は ValueError。"""
    code = normalize(value)
    if code is None:
        raise ValueError(f"unknown language: {value!r} (use en or ja)")
    os.environ[ENV_KEY] = code
    return code


def tr(ja, en):
    """現在の言語に合うほうの文字列を返す。tr("日本語", "English")"""
    return en if language() == "en" else ja


def desc(item):
    """場所などの説明文を現在の言語で返す。

    英語モードでは desc_en を使う。自作シーンなどで desc_en が無ければ
    desc（日本語）をそのまま使う。
    """
    if language() == "en":
        return item.get("desc_en") or item["desc"]
    return item["desc"]
