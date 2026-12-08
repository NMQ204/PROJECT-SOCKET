"""
lanchat/protocol.py - NGUOI A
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

Quy uoc:
  - send_frame() dung sendall() va chi nen dung cho payload nho (tin chat/header).
    Voi file, caller chi gui header bang send_frame(), sau do tu sendall() tung chunk
    de khong phai nap ca file vao bo nho.
  - recv_header() tra [] khi peer dong dung ranh gioi frame; raise ConnectionError
    neu peer dong giua header. Header dai qua MAX_HEADER -> ValueError.
  - recv_exact() lap recv() cho du so byte; thieu byte -> ConnectionError.
  - Ten khong duoc chua "|", newline, control character; toi da 64 byte UTF-8.
    File name khong duoc chua "|" hay newline.
"""
from typing import Optional

UDP_PORT = 9999
BROADCAST_INTERVAL = 3      # giay
PEER_TIMEOUT = 10           # giay
MAX_HEADER = 1024           # byte, chong header rac/qua dai
MAX_NAME_BYTES = 64         # byte UTF-8, gioi han ten peer
RECV_CHUNK = 64 * 1024      # byte, kich thuoc moi lan recv trong recv_exact

VALID_STATUSES = ("online", "away")


# --- TCP framing -----------------------------------------------------------

def send_frame(sock, header: str, payload: bytes = b"") -> None:
    """Gui 1 frame: header + '\\n' + payload. Luon dung sendall().

    Vi du: send_frame(sock, f"MSG|{len(data)}", data)

    Header phai la str khong rong, khong chua '\\n'/'\r'. Payload la bytes-like.
    Khong truyen ca file vao day; hay gui header roi stream tung chunk.
    """
    if not isinstance(header, str):
        raise TypeError("header must be str")
    if not header:
        raise ValueError("header must not be empty")
    if "\n" in header or "\r" in header:
        raise ValueError("header must not contain newline characters")

    header_bytes = header.encode("utf-8")
    if len(header_bytes) > MAX_HEADER:
        raise ValueError(f"header too long (>{MAX_HEADER} bytes)")

    if not isinstance(payload, (bytes, bytearray, memoryview)):
        raise TypeError("payload must be bytes-like")
    payload_bytes = bytes(payload)

    sock.sendall(header_bytes + b"\n" + payload_bytes)


def recv_header(sock, max_len: int = MAX_HEADER) -> list[str]:
    """Doc tung byte cho toi '\\n', tra ve header da tach theo '|'.

    "MSG|12" -> ["MSG", "12"]
    Tra ve [] neu ben kia da dong ket noi (recv tra ve b"").
    Raise ValueError neu header rong, sai UTF-8, hoac dai hon max_len.
    Raise ConnectionError neu ben kia dong giua header.
    """
    if not isinstance(max_len, int) or isinstance(max_len, bool) or max_len <= 0:
        raise ValueError("max_len must be a positive int")

    buf = bytearray()
    while True:
        chunk = sock.recv(1)
        if not chunk:
            if not buf:
                return []
            raise ConnectionError("connection closed in the middle of a frame header")

        if chunk == b"\n":
            break

        buf.extend(chunk)
        if len(buf) > max_len:
            raise ValueError(f"frame header too long (>{max_len} bytes)")

    # Chap nhan ca CRLF (tien cho netcat tren Windows), nhung giao thuc chuan la LF.
    if buf.endswith(b"\r"):
        del buf[-1:]
    if not buf:
        raise ValueError("empty frame header")

    try:
        header = bytes(buf).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("frame header is not valid UTF-8") from exc

    return header.split("|")


def recv_exact(sock, n: int) -> bytes:
    """Nhan DUNG n byte. recv() co the tra ve it hon -> phai lap.

    Raise ConnectionError neu ket noi dut truoc khi du n byte.
    n == 0 tra ve b"".
    """
    if not isinstance(n, int) or isinstance(n, bool):
        raise TypeError("n must be int")
    if n < 0:
        raise ValueError("n must be >= 0")
    if n == 0:
        return b""

    chunks = []
    remaining = n
    while remaining > 0:
        chunk = sock.recv(min(RECV_CHUNK, remaining))
        if not chunk:
            received = n - remaining
            raise ConnectionError(
                f"connection closed after {received} of {n} bytes"
            )
        chunks.append(chunk)
        remaining -= len(chunk)

    return b"".join(chunks)


# --- UDP helpers -----------------------------------------------------------

def validate_name(name: str) -> None:
    """Validate a peer name before it is put on the wire or shown in the UI."""
    if not isinstance(name, str):
        raise TypeError("name must be str")
    if not name:
        raise ValueError("name must not be empty")
    if name != name.strip():
        raise ValueError("name must not start/end with whitespace")
    if any(ch in name for ch in ("|", "\n", "\r")):
        raise ValueError("name must not contain '|' or newline characters")
    # Reject C0/C1 controls, including ESC, so a peer cannot inject terminal
    # escape sequences into another user's console via its name.
    if any(ord(ch) < 32 or 0x7F <= ord(ch) <= 0x9F for ch in name):
        raise ValueError("name must not contain control characters")
    try:
        encoded = name.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("name must be valid UTF-8") from exc
    if len(encoded) > MAX_NAME_BYTES:
        raise ValueError(
            f"name too long (>{MAX_NAME_BYTES} bytes UTF-8)"
        )


# Backward-compatible private alias while Part B migrates to validate_name().
_validate_name = validate_name


def _validate_port(tcp_port: int) -> None:
    if not isinstance(tcp_port, int) or isinstance(tcp_port, bool):
        raise TypeError("tcp_port must be int")
    if not 1 <= tcp_port <= 65535:
        raise ValueError("tcp_port must be in range 1..65535")


def _validate_status(status: str) -> None:
    if not isinstance(status, str):
        raise TypeError("status must be str")
    if status not in VALID_STATUSES:
        raise ValueError("status must be 'online' or 'away'")


def is_valid_port_text(value: str) -> bool:
    """Chi chap nhan chu so ASCII, tranh int('１２３') cua Python.

    Gioi han 5 ky tu truoc khi goi int() de mot datagram rac co port dai
    hang nghin chu so khong lam crash listener.
    """
    if not isinstance(value, str):
        return False
    if not value.isascii() or not value.isdigit() or len(value) > 5:
        return False
    return 1 <= int(value) <= 65535


# Backward-compatible private alias while Part B migrates to is_valid_port_text().
_is_valid_port_text = is_valid_port_text


def make_hello(name: str, tcp_port: int, status: str) -> bytes:
    validate_name(name)
    _validate_port(tcp_port)
    _validate_status(status)
    return f"HELLO|{name}|{tcp_port}|{status}".encode("utf-8")


def make_bye(name: str, tcp_port: int) -> bytes:
    validate_name(name)
    _validate_port(tcp_port)
    return f"BYE|{name}|{tcp_port}".encode("utf-8")


def parse_udp(data: bytes) -> Optional[list[str]]:
    """Tra ve list cac truong, hoac None neu goi hong (bo qua goi hong, khong crash).

    HELLO hop le -> ["HELLO", name, tcp_port, status]
    BYE hop le   -> ["BYE", name, tcp_port]
    """
    if not isinstance(data, (bytes, bytearray, memoryview)):
        return None
    try:
        text = bytes(data).decode("utf-8")
    except UnicodeDecodeError:
        return None

    parts = text.split("|")
    if not parts:
        return None

    if parts[0] == "HELLO":
        if len(parts) != 4:
            return None
        _, name, port_text, status = parts
        if not is_valid_port_text(port_text):
            return None
        try:
            validate_name(name)
            _validate_status(status)
        except (TypeError, ValueError):
            return None
        return parts

    if parts[0] == "BYE":
        if len(parts) != 3:
            return None
        _, name, port_text = parts
        if not is_valid_port_text(port_text):
            return None
        try:
            validate_name(name)
        except (TypeError, ValueError):
            return None
        return parts

    return None
