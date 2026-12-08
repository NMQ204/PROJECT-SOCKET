"""
ui.py - NGUOI B
===============
Moi thu in ra man hinh tu thread mang PHAI di qua ui.show(), khong print() truc tiep.

Ban nay da chay duoc (dua tren option_a_prompt_toolkit.py cua thay):
trong `with patch_stdout()`, print() tu thread khac duoc in PHIA TREN dong dang go
va chu dang go duoc ve lai tu dong. B co the doi sang option b (tu ve lai) neu con thoi gian,
mien la giu nguyen ten ham show/progress/prompt.
"""
import threading
from typing import Optional

from prompt_toolkit import PromptSession
from prompt_toolkit.patch_stdout import patch_stdout

_screen_lock = threading.Lock()

# Tao PromptSession LUC CAN (lan dau goi prompt()), khong tao luc import.
# Tren Windows, PromptSession() doi phai co console that; neu tao ngay luc
# import thi chi can `import lanchat.discovery` (vi du khi chay test, hoac
# stdout bi chuyen huong) la crash voi NoConsoleScreenBufferError.
_session: Optional[PromptSession[str]] = None


def show(text: str) -> None:
    """In 1 dong phia tren dong dang go. An toan khi goi tu nhieu thread."""
    with _screen_lock:
        print(text)


def info(text: str) -> None:
    """Thong bao he thong, vi du: [*] Connected to Minh"""
    show(f"[*] {text}")


def error(text: str) -> None:
    show(f"[!] {text}")


def progress(label: str, percent: int) -> None:
    """Hien tien do gui/nhan file. Goi o cac moc 10%, 20%, ... de khong spam man hinh."""
    # TODO(B): co the lam dep hon (cap nhat cung 1 dong) neu con thoi gian
    show(f"[*] {label} ... {percent}%")


def prompt() -> str:
    """Doc 1 dong nguoi dung go. Phai duoc goi BEN TRONG `with patch_stdout():`."""
    global _session
    if _session is None:
        _session = PromptSession()
    return _session.prompt("> ")


def screen():
    """Dung o lanchat/cli.py:  with ui.screen(): ...vong lap lenh..."""
    return patch_stdout()
