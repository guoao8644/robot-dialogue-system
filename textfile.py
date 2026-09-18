"""学生が編集するテキストファイル（settings.txt / prompt.txt）の読み込み。

Windows のメモ帳は「UTF-8 (BOM 付き)」「Unicode (UTF-16)」「ANSI (日本語版
では Shift-JIS)」でも保存できてしまう。そのまま utf-8 で読むと

  - BOM 付き  … 1 行目の設定が黙って無視される（API キーが読めない）
  - ANSI 保存 … UnicodeDecodeError で起動できない

という、原因の分かりにくい失敗になる。どの保存形式でも読めるようにする。
"""

# 先頭の BOM で判別できる形式。バイト列が一致したときだけその符号化で読む。
BOMS = (
    (b"\xef\xbb\xbf", "utf-8-sig"),   # UTF-8 (BOM 付き)
    (b"\xff\xfe", "utf-16"),          # UTF-16 LE（メモ帳の「Unicode」）
    (b"\xfe\xff", "utf-16"),          # UTF-16 BE
)
# BOM が無い場合に試す順番。cp932 は日本語版 Windows の「ANSI」。
FALLBACKS = ("utf-8", "cp932")


def read_text(path):
    """settings.txt / prompt.txt を保存形式によらず読み込む。"""
    with open(path, "rb") as f:
        raw = f.read()

    for bom, encoding in BOMS:
        if raw.startswith(bom):
            return raw.decode(encoding)

    last_error = None
    for encoding in FALLBACKS:
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError as e:
            last_error = e
    raise UnicodeDecodeError(
        last_error.encoding, last_error.object, last_error.start, last_error.end,
        f"{path} の文字コードを判別できませんでした。"
        "テキストエディタで「UTF-8」を選んで保存し直してください")
