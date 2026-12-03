"""
protocol.py - NGUOI A
=====================
Giao thuc (da chot, KHONG tu y doi - neu doi phai bao nguoi kia):

UDP (1 datagram, UTF-8, cong 9999):
    HELLO|<name>|<tcp_port>|<status>      gui moi 3 giay
    BYE|<name>|<tcp_port>                 gui 1 lan khi /quit

TCP: moi frame = 1 dong header ket thuc bang "\n", sau do dung <len> BYTE du lieu.
    HI|<name>|<tcp_port>|<kind>\n         frame dau tien cua MOI ket noi; kind = chat | file
    MSG|<len>\n<len byte UTF-8>           1 tin chat (len = so BYTE, khong phai so ky tu)
    FILE|<len>|<filename>\n<len byte>     chi tren ket noi kind=file
    BYE\n                                 dong chat
"""

UDP_PORT = 9999
BROADCAST_INTERVAL = 3      # giay
PEER_TIMEOUT = 10           # giay
MAX_HEADER = 1024           # byte, chong header rac/qua dai


def send_frame(sock, header: str, payload: bytes = b"") -> None:
    """Gui 1 frame: header + '\\n' + payload. Luon dung sendall().

    Vi du: send_frame(sock, f"MSG|{len(data)}", data)
    """
    # TODO(A): sock.sendall(header.encode("utf-8") + b"\n" + payload)
    raise NotImplementedError


def recv_header(sock) -> list:
    """Doc tung byte (hoac tung khuc) cho toi '\\n', tra ve header da tach theo '|'.

    "MSG|12" -> ["MSG", "12"]
    Tra ve [] neu ben kia da dong ket noi (recv tra ve b"").
    Raise ValueError neu header dai hon MAX_HEADER.
    """
    # TODO(A)
    raise NotImplementedError


def recv_exact(sock, n: int) -> bytes:
    """Nhan DUNG n byte. recv() co the tra ve it hon -> phai lap.

    Raise ConnectionError neu ket noi dut truoc khi du n byte.
    """
    # TODO(A)
    raise NotImplementedError


# --- UDP helpers -----------------------------------------------------------

def make_hello(name: str, tcp_port: int, status: str) -> bytes:
    return f"HELLO|{name}|{tcp_port}|{status}".encode("utf-8")


def make_bye(name: str, tcp_port: int) -> bytes:
    return f"BYE|{name}|{tcp_port}".encode("utf-8")


def parse_udp(data: bytes):
    """Tra ve list cac truong, hoac None neu goi hong (bo qua goi hong, khong crash)."""
    try:
        parts = data.decode("utf-8").split("|")
    except UnicodeDecodeError:
        return None
    if parts[0] == "HELLO" and len(parts) == 4 and parts[2].isdigit():
        return parts
    if parts[0] == "BYE" and len(parts) == 3 and parts[2].isdigit():
        return parts
    return None
