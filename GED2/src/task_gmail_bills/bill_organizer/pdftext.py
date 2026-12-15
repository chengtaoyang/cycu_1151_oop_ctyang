"""用 poppler 的 pdftotext 把 PDF 轉成保留版面的文字。"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path


class PdfError(RuntimeError):
    pass


def _pdftotext() -> str:
    exe = shutil.which("pdftotext") or "/opt/homebrew/bin/pdftotext"
    if not Path(exe).exists():
        raise PdfError("找不到 pdftotext，請先執行：brew install poppler")
    return exe


def pdf_to_text(data: bytes) -> str:
    with tempfile.TemporaryDirectory(prefix="bills-pdf-") as d:
        src = Path(d) / "in.pdf"
        src.write_bytes(data)
        proc = subprocess.run(
            [_pdftotext(), "-layout", "-enc", "UTF-8", str(src), "-"],
            capture_output=True,
            timeout=60,
        )
    if proc.returncode != 0:
        raise PdfError(f"pdftotext 失敗：{proc.stderr.decode(errors='replace').strip()}")
    return proc.stdout.decode("utf-8", errors="replace")
