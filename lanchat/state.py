"""
state.py - NGUOI B (A chi doc qua cac ham cua discovery.py)
==========================================================
Du lieu dung chung giua cac thread. MOI lan doc/ghi deu phai giu `lock`.
"""
import threading
from dataclasses import dataclass, field

lock = threading.RLock()


@dataclass
class Peer:
    name: str
    ip: str
    tcp_port: int
    status: str            # "online" | "away"
    last_seen: float       # time.time() lan cuoi nghe HELLO


@dataclass
class ChatConn:
    peer_name: str
    sock: object                       # socket.socket
    history: list = field(default_factory=list)   # ["[Minh] hi", ...]
    unread: list = field(default_factory=list)    # tin chua doc (khi khong phai partner hien tai)


# Thong tin cua chinh minh (lanchat/cli.py dien luc khoi dong)
my_name = ""
my_tcp_port = 0
my_status = "online"

# name -> Peer (discovery.py cap nhat)
peers: dict = {}

# name -> ChatConn (chat.py cap nhat). Moi peer toi da 1 ket noi chat.
chats: dict = {}

# Ten partner dang chat, hoac None
current_partner = None

# Co dung chuong trinh
running = True
