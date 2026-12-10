"""
ui.py - NGUOI B
===============
Moi thu in ra man hinh tu thread mang PHAI di qua ui.show(), khong print() truc tiep.

Ban nay da chay duoc (dua tren option_a_prompt_toolkit.py cua thay):
trong `with patch_stdout()`, print() tu thread khac duoc in PHIA TREN dong dang go
va chu dang go duoc ve lai tu dong. B co the doi sang option b (tu ve lai) neu con thoi gian,
mien la giu nguyen ten ham show/progress/prompt.
"""
import re
import threading
from typing import Dict, Optional

from prompt_toolkit import PromptSession
from prompt_toolkit.patch_stdout import patch_stdout

_screen_lock = threading.Lock()

# Tao PromptSession LUC CAN (lan dau goi prompt()), khong tao luc import.
# Tren Windows, PromptSession() doi phai co console that; neu tao ngay luc
# import thi chi can `import lanchat.discovery` (vi du khi chay test, hoac
# stdout bi chuyen huong) la crash voi NoConsoleScreenBufferError.
_session: Optional[PromptSession[str]] = None

# Tien do file dang chay: label ("Sending a.pdf") -> phan tram.
# Hien tren THANH DUOI CUNG cua man hinh (bottom toolbar), moi lan co moc moi
# thi thanh nay ve lai tai cho, khong in them dong moi.
_progress_lock = threading.Lock()
_progress: Dict[str, int] = {}
# "Receiving a.pdf" -> ten nguoi gui. Can de xoa dung muc khi nhan file bi loi,
# vi thong bao loi ben nhan chi co ten nguoi gui, khong co ten file.
_receiving_from: Dict[str, str] = {}

_RECEIVING_RE = re.compile(r"^Receiving (.+) \([\d.]+ [KMG]?B\) from (.+)$")
_SEND_FAILED_RE = re.compile(r"^Failed to send ([^:]+): ")
_RECV_FAILED_RE = re.compile(r"^File transfer from (.+?) failed: ")


def show(text: str) -> None:
    """In 1 dong phia tren dong dang go. An toan khi goi tu nhieu thread."""
    with _screen_lock:
        print(text)


def info(text: str) -> None:
    """Thong bao he thong, vi du: [*] Connected to Minh"""
    match = _RECEIVING_RE.match(text)
    if match:
        with _progress_lock:
            _receiving_from[f"Receiving {match.group(1)}"] = match.group(2)
    show(f"[*] {text}")


def error(text: str) -> None:
    _forget_failed_transfer(text)
    show(f"[!] {text}")


def progress(label: str, percent: int) -> None:
    """Hien tien do gui/nhan file. Goi o cac moc 10%, 20%, ... de khong spam man hinh.

    Khi dang go lenh: tien do nam o thanh duoi cung va duoc cap nhat tai cho.
    Toi 100% thi xoa khoi thanh duoi va in 1 dong "... 100%" de con lai trong lich su.
    """
    if _session is None:
        # Chua co prompt (vi du khi chay test): in tung dong nhu cu.
        show(f"[*] {label} ... {percent}%")
        return

    with _progress_lock:
        if percent >= 100:
            _progress.pop(label, None)
            _receiving_from.pop(label, None)
        else:
            _progress[label] = percent
    _refresh_toolbar()
    if percent >= 100:
        show(f"[*] {label} ... 100%")


def _toolbar_text() -> str:
    """Noi dung thanh duoi, vi du:  Sending a.pdf [####------] 40%"""
    with _progress_lock:
        items = list(_progress.items())
    parts = []
    for label, percent in items:
        bar = "#" * (percent // 10) + "-" * (10 - percent // 10)
        parts.append(f" {label} [{bar}] {percent}% ")
    return "|".join(parts)


def _refresh_toolbar() -> None:
    """Bat/tat thanh duoi roi yeu cau prompt_toolkit ve lai.

    app.invalidate() an toan khi goi tu thread khac (thread gui/nhan file).
    """
    session = _session
    if session is None:
        return
    with _progress_lock:
        has_transfer = bool(_progress)
    session.bottom_toolbar = _toolbar_text if has_transfer else None
    session.app.invalidate()


def _forget_failed_transfer(text: str) -> None:
    """Gui/nhan file bi loi thi khong bao gio toi 100%: xoa muc do khoi thanh duoi."""
    match = _SEND_FAILED_RE.match(text)
    if match:
        labels = [f"Sending {match.group(1)}"]
    else:
        match = _RECV_FAILED_RE.match(text)
        if not match:
            return
        with _progress_lock:
            labels = [
                label for label, sender in _receiving_from.items()
                if sender == match.group(1)
            ]
    with _progress_lock:
        for label in labels:
            _progress.pop(label, None)
            _receiving_from.pop(label, None)
    _refresh_toolbar()


def prompt() -> str:
    """Doc 1 dong nguoi dung go. Phai duoc goi BEN TRONG `with patch_stdout():`."""
    global _session
    if _session is None:
        _session = PromptSession()
    return _session.prompt("> ")


def screen():
    """Dung o lanchat/cli.py:  with ui.screen(): ...vong lap lenh..."""
    return patch_stdout()
