"""刪除程式的互動詢問。輸入、輸出函式可以替換，方便測試。

輸入結束（EOF，例如 Ctrl-D 或沒有終端機）一律當成「取消」／「結束」，絕不當成同意刪除。
"""

from __future__ import annotations

from typing import Callable

EACH, ALL, CANCEL = "each", "all", "cancel"
DELETE, SKIP, RESTORE, DELETE_REST, QUIT = "y", "n", "r", "a", "q"


class Prompter:
    def __init__(self, input_fn: Callable[[str], str] = input, out: Callable[[str], None] = print):
        self._input = input_fn
        self._out = out

    def _read(self, prompt: str) -> str | None:
        try:
            return self._input(prompt).strip()
        except EOFError:
            self._out("")
            return None

    def menu(self, summary: str) -> str:
        self._out(summary)
        self._out("  [1] 逐一詢問")
        self._out("  [2] 全部直接刪除")
        self._out("  [3] 取消")
        while True:
            ans = self._read("請選擇：")
            if ans is None or ans == "3":
                return CANCEL
            if ans == "1":
                return EACH
            if ans == "2":
                return ALL
            self._out("請輸入 1、2 或 3。")

    def confirm_all(self, count: int) -> bool:
        ans = self._read(f"確定要刪除全部 {count} 個項目？刪除的檔案會進垃圾桶。請輸入 yes 確認：")
        return ans == "yes"

    def ask(self, description: str) -> str:
        self._out(description)
        self._out("  y：刪除   n：這次跳過   r：還原（把檔案複製回已刪除的那一邊）")
        self._out("  a：剩下的全部刪除   q：結束")
        while True:
            ans = self._read("> ")
            if ans is None:
                return QUIT
            ans = ans.lower()
            if ans in (DELETE, SKIP, RESTORE, QUIT):
                return ans
            if ans == DELETE_REST:
                return DELETE_REST if self.confirm_rest() else self.ask(description)
            self._out("請輸入 y、n、r、a 或 q。")

    def confirm_rest(self) -> bool:
        ans = self._read("剩下的全部刪除？請輸入 yes 確認（其他輸入回到這一筆）：")
        return ans == "yes"
