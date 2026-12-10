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
import os
import socket
import threading

from . import filetransfer
from . import protocol
from . import state
from . import ui


_server = None    # socket dang listen, dong trong close_all()

# Ket noi dang NHAN file: socket -> thread dang chay receive_file.
# Khi /quit, close_all() dong cac socket nay va doi thread xoa file .part,
# vi thread daemon se bi giet ngay khi chuong trinh thoat (khong kip don dep).
_file_conns = {}
_file_lock = threading.Lock()
_FILE_CLEANUP_WAIT = 3.0    # giay toi da doi moi thread nhan file don dep

# Tat ca socket chat dang mo voi tung peer (bao ve bang state.lock).
# Neu 2 ben go /chat nhau gan nhu cung luc thi moi ben mo 1 ket noi -> co 2
# ket noi giua 2 nguoi, state.chats chi giu 1. /leave va /quit phai dong HET,
# neu khong ket noi thu hai van song va ben kia van gui tin toi duoc.
_chat_socks = {}            # ten peer -> set socket

MAX_MSG_BYTES = 64 * 1024   # 1 tin chat toi da 64 KB; chong peer gui MSG|<so khong lo> lam day RAM
_HI_TIMEOUT = 10.0          # giay cho frame HI dau tien; ket noi im lang qua lau thi dong


def _clean(text):
    """Thay ky tu dieu khien (ESC, \\r, ...) bang '?' truoc khi in.

    Khong co buoc nay, peer co the gui chuoi escape ANSI de xoa man hinh /
    gia mao dong thong bao tren terminal cua minh.
    """
    return "".join(
        "?" if (ord(ch) < 32 and ch != "\t") or 0x7F <= ord(ch) <= 0x9F else ch
        for ch in text
    )


def _parse_msg_len(text):
    """'12' -> 12. Tra ve None neu khong phai so ASCII hop le hoac qua MAX_MSG_BYTES."""
    if not text.isascii() or not text.isdigit() or len(text) > 10:
        return None
    n = int(text)
    return n if n <= MAX_MSG_BYTES else None


def _enable_keepalive(sock):
    """Bat TCP keepalive de phat hien partner mat mang dot ngot (rut day, tat Wi-Fi).

    Neu khong co, ket noi chat "chet" ma khong co FIN/RST se treo recv() mai mai.
    """
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        if hasattr(socket, "SIO_KEEPALIVE_VALS"):            # Windows
            sock.ioctl(socket.SIO_KEEPALIVE_VALS, (1, 10_000, 3_000))
        else:                                                # Linux / macOS
            for opt, value in (("TCP_KEEPIDLE", 10), ("TCP_KEEPINTVL", 3), ("TCP_KEEPCNT", 3)):
                if hasattr(socket, opt):
                    sock.setsockopt(socket.IPPROTO_TCP, getattr(socket, opt), value)
    except (OSError, ValueError):
        pass


def start_acceptor(port):
    global _server
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name == "nt":
        # Windows: SO_REUSEADDR cho phep 2 chuong trinh cung bind 1 cong (nguy hiem).
        # SO_EXCLUSIVEADDRUSE thi nguoc lai: dam bao chi minh giu cong nay.
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        # Linux/macOS: cho bind lai ngay sau /quit, khong bi ket TIME_WAIT.
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        srv.bind(("", port))
    except OSError:
        srv.close()
        ui.error(f"Port {port} is in use, try another --port")
        raise SystemExit(1)
    srv.listen()
    _server = srv
    threading.Thread(target=_acceptor, args=(srv,), daemon=True).start()
    ui.info(f"Listening on TCP port {port}")


def open_chat(peer):
    with state.lock:
        conn = state.chats.get(peer.name)
        alive = conn is not None and conn.sock is not None

    if not alive:
        sock = None
        try:
            sock = socket.create_connection((peer.ip, peer.tcp_port), timeout=5)
            sock.settimeout(None)
            _enable_keepalive(sock)
            protocol.send_frame(sock, f"HI|{state.my_name}|{state.my_tcp_port}|chat")
        except OSError as e:
            if sock is not None:
                sock.close()                 # ket noi duoc nhung gui HI loi -> khong de ro socket
            ui.error(f"Cannot connect to {peer.name} ({peer.ip}:{peer.tcp_port}): {e}")
            return
        with state.lock:
            old = state.chats.get(peer.name)
            conn = state.ChatConn(peer.name, sock)
            if old:
                conn.history, conn.unread = old.history, old.unread
            state.chats[peer.name] = conn
            _chat_socks.setdefault(peer.name, set()).add(sock)
        threading.Thread(target=_chat_receiver, args=(peer.name, sock), daemon=True).start()
        ui.info(f"Connected to {peer.name} ({peer.ip}:{peer.tcp_port})")

    with state.lock:
        state.current_partner = peer.name
        conn = state.chats[peer.name]
        unread = conn.unread
        conn.unread = []
    if unread:
        ui.info(f"Switched to {peer.name} - {len(unread)} unread:")
        for line in unread:
            ui.show(line)
    else:
        ui.info(f"Now chatting with {peer.name}")


def send_text(text):
    with state.lock:
        name = state.current_partner
        conn = state.chats.get(name) if name else None
        sock = conn.sock if conn else None
    if conn is None or sock is None:
        ui.error("No chat open, use /chat <name>")
        return

    data = text.encode("utf-8")
    if len(data) > MAX_MSG_BYTES:
        ui.error(f"Message too long ({len(data)} bytes, max {MAX_MSG_BYTES})")
        return
    try:
        protocol.send_frame(sock, f"MSG|{len(data)}", data)
    except (OSError, ValueError) as e:
        ui.error(f"Send failed: {e}")
        return
    with state.lock:
        conn.history.append(f"[{state.my_name}] {text}")
    ui.show(f"[{state.my_name}] {text}")


def leave():
    with state.lock:
        name = state.current_partner
        conn = state.chats.get(name) if name else None
        socks = set(_chat_socks.pop(name, ())) if name else set()
        if conn:
            if conn.sock is not None:
                socks.add(conn.sock)
            conn.sock = None            # danh dau: minh tu dong, receiver khong bao "disconnected"
        state.current_partner = None
    if name is None:
        ui.error("No chat open")
        return
    for sock in socks:                  # dong ca ket noi thu hai (neu 2 ben tung /chat cung luc)
        _close_conn(sock)
    ui.info(f"Left chat with {name}")


def close_all():
    with state.lock:
        socks = {c.sock for c in state.chats.values() if c.sock is not None}
        for group in _chat_socks.values():
            socks.update(group)
        _chat_socks.clear()
        for c in state.chats.values():
            c.sock = None
        state.current_partner = None
    for sock in socks:
        _close_conn(sock)
    if _server is not None:
        try:
            _server.close()              # accept() trong _acceptor se nem OSError va thoat
        except OSError:
            pass

    # Dang nhan file ma /quit: shutdown() lam recv() trong receive_file loi ngay,
    # receive_file bao loi va tu xoa file .part; join() de cho no lam xong.
    with _file_lock:
        receiving = list(_file_conns.items())
    for sock, _thread in receiving:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
    for _sock, thread in receiving:
        thread.join(timeout=_FILE_CLEANUP_WAIT)


def _close_conn(sock):
    """Gui BYE roi dong. shutdown() de thread receiver dang cho recv() thoat ra ngay."""
    try:
        protocol.send_frame(sock, "BYE")
    except OSError:
        pass
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    sock.close()


def _acceptor(srv):
    while state.running:
        try:
            sock, addr = srv.accept()
        except OSError:
            break
        threading.Thread(target=_handle_conn, args=(sock, addr), daemon=True).start()


def _handle_conn(sock, addr):
    try:
        # Ket noi chi connect ma khong gui gi se giu thread nay mai -> dat timeout cho HI.
        sock.settimeout(_HI_TIMEOUT)
        header = protocol.recv_header(sock)
        sock.settimeout(None)       # file transfer tu dat timeout rieng; chat thi cho vo han
    except (OSError, ValueError):
        sock.close()
        return
    if len(header) != 4 or header[0] != "HI" or not protocol.is_valid_port_text(header[2]):
        ui.error(f"Bad first frame from {addr[0]}, closing")
        sock.close()
        return
    _, name, _port, kind = header
    try:
        protocol.validate_name(name)    # chan ten rong / co ky tu dieu khien
    except (TypeError, ValueError):
        ui.error(f"Bad peer name from {addr[0]}, closing")
        sock.close()
        return

    if kind == "file":
        with _file_lock:
            _file_conns[sock] = threading.current_thread()
        try:
            filetransfer.receive_file(sock, name)   # phan cua ban kia
        finally:
            with _file_lock:
                _file_conns.pop(sock, None)
        return
    if kind != "chat":
        sock.close()
        return

    _enable_keepalive(sock)
    with state.lock:
        old = state.chats.get(name)
        conn = state.ChatConn(name, sock)
        if old:                                  # giu lai lich su cu neu tung chat
            conn.history, conn.unread = old.history, old.unread
        state.chats[name] = conn
        _chat_socks.setdefault(name, set()).add(sock)
    ui.info(f"{name} connected to you")
    _chat_receiver(name, sock)


def _chat_receiver(name, sock):
    reason = "connection lost"
    try:
        while True:
            header = protocol.recv_header(sock)
            if not header:
                break
            if header[0] == "BYE":
                reason = "left the chat"
                break
            if header[0] == "MSG" and len(header) == 2:
                length = _parse_msg_len(header[1])
                if length is None:
                    ui.error(f"Bad message size from {name}: {_clean(header[1])[:20]}")
                    break
                text = _clean(protocol.recv_exact(sock, length).decode("utf-8", "replace"))
                line = f"[{name}] {text}"
                n = 0
                with state.lock:
                    conn = state.chats[name]
                    conn.history.append(line)
                    is_current = (state.current_partner == name)
                    if not is_current:
                        conn.unread.append(line)
                        n = len(conn.unread)
                if is_current:
                    ui.show(line)
                else:
                    ui.info(f"New message from {name} ({n} unread)")
            else:
                ui.error(f"Unknown frame from {name}: {_clean(header[0])[:20]}")
                break
    except (OSError, ValueError, ConnectionError):
        pass                                     # rot mang giua chung
    finally:
        sock.close()
        with state.lock:
            group = _chat_socks.get(name)
            if group is not None:
                group.discard(sock)
                if not group:
                    del _chat_socks[name]
            c = state.chats.get(name)
            closed_by_peer = False
            if c is not None and c.sock is sock:
                closed_by_peer = True
                c.sock = None                    # giu lich su, bo socket chet
                if state.current_partner == name:
                    state.current_partner = None
        if closed_by_peer and state.running:
            ui.info(f"{name} {reason}")
