"""各廠商的辨識與解析規則。

每個模組提供：
- matches(msg) -> bool：這封信是否屬於該廠商
- 解析函式：輸入純文字（PDF 轉出或網頁），輸出 Bill
解析失敗一律丟出 ParseError，由主流程記錄到「未處理」清單。
"""


class ParseError(ValueError):
    pass


class Ignore(Exception):
    """屬於該廠商但不是要處理的帳單（例如 YouTube 發票、計費方式通知）。"""
