"""
lanchat/chat.py - NGUOI B
=================
TCP acceptor + 1 thread receiver cho moi ket noi.

Acceptor: accept() -> start thread _handle_conn(sock, addr)
_handle_conn: doc frame dau tien HI|name|port|kind
    kind == "file" -> filetransfer.receive_file(sock, name)   (code cua A)
    kind == "chat" -> dang ky vao state.chats roi chay _chat_receiver

Tin den:
    - neu name == state.current_partner -> ui.show(f"[{name}] {text}")
    - nguoc lai -> them vao unread, ui.info(f"New message from {name} ({n} unread)")
"""
import socket
import threading

from . import filetransfer
from . import protocol
from . import state
from . import ui


def start_acceptor(port: int) -> None:
    """Tao socket TCP lang nghe tren port va chay thread acceptor."""
    # TODO(B): socket(), setsockopt SO_REUSEADDR, bind(("", port)), listen(), thread _acceptor
    ui.info(f"Listening on TCP port {port}  (TODO: acceptor chua lam)")


def open_chat(peer) -> None:
    """Lenh /chat. Dung lai ket noi da co (neu peer da ket noi toi minh), neu chua thi connect.

    Ket noi xong: gui HI|my_name|my_port|chat, chay thread _chat_receiver,
    dat state.current_partner, in lai cac tin chua doc.
    Loi ket noi (peer da offline) -> ui.error, KHONG crash.
    """
    # TODO(B)
    ui.error("open_chat: TODO(B)")


def send_text(text: str) -> None:
    """Gui 1 dong cho partner hien tai: MSG|<len byte>."""
    # TODO(B): neu chua co partner -> ui.error("No chat open, use /chat <name>")
    ui.error("send_text: TODO(B)")


def leave() -> None:
    """Lenh /leave: gui BYE, dong ket noi voi partner hien tai."""
    # TODO(B)
    pass


def close_all() -> None:
    """Goi khi /quit: gui BYE va dong moi ket noi."""
    # TODO(B)
    pass


def _acceptor(server_sock) -> None:
    # TODO(B)
    pass


def _handle_conn(sock, addr) -> None:
    # TODO(B)
    pass


def _chat_receiver(name: str, sock) -> None:
    """Lap: recv_header -> MSG: recv_exact -> hien thi / luu unread; BYE hoac [] -> bao ngat, don dep."""
    # TODO(B)
    pass
