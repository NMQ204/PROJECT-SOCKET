"""
lanchat/discovery.py - NGUOI A
======================
2 thread UDP: broadcaster (gui HELLO moi 3 giay) va listener (nhan HELLO/BYE,
cap nhat state.peers). Peer khong nghe thay qua PEER_TIMEOUT giay bi xoa.

Quy uoc:
  - 1 socket UDP duy nhat cho ca send va recv; bind 1 lan trong start().
  - Socket options phai set TRUOC bind: SO_REUSEADDR, SO_REUSEPORT (neu co),
    SO_BROADCAST. Bind vao ("", protocol.UDP_PORT).
  - Bo qua broadcast cua chinh minh bang cap (name, tcp_port), KHONG chi bang ten.
  - IP cua peer lay tu addr cua recvfrom, khong tin IP trong goi.
  - Moi lan doc/ghi state.peers phai giu state.lock; notify online/offline
    duoc goi NGOAI lock de tranh treo.
"""
import socket
import threading
import time
from dataclasses import replace
from typing import Optional

from . import protocol
from . import state
from . import ui

_bcast_addr = "255.255.255.255"
_sock: Optional[socket.socket] = None
_threads: list[threading.Thread] = []
_started = False

# name -> Peer snapshot of the last HELLO seen, including peers that later
# timed out. A live chat may still be usable after UDP discovery goes quiet.
_known_peers: dict[str, state.Peer] = {}

_lifecycle_lock = threading.Lock()
_send_lock = threading.Lock()
_stop_event = threading.Event()
_wake_event = threading.Event()

_RECV_SIZE = 2048
_RECV_TIMEOUT = 1.0
_JOIN_TIMEOUT = 2.0


# --- public API ------------------------------------------------------------

def start(bcast_addr: str = "255.255.255.255") -> None:
    """Tao socket UDP va chay 2 thread daemon. Doc state.my_name / my_tcp_port / my_status."""
    global _bcast_addr, _sock, _threads, _started
    global _stop_event, _wake_event

    with _lifecycle_lock:
        if _started:
            ui.info("Discovery is already running")
            return

        with state.lock:
            name = state.my_name
            tcp_port = state.my_tcp_port
            status = state.my_status

        # Validate identity truoc khi tao thread: mot ten/port sai khong duoc
        # lam broadcaster crash roi im lang khong ro ly do.
        try:
            protocol.make_hello(name, tcp_port, status)
        except (TypeError, ValueError) as exc:
            ui.error(f"Cannot start discovery: {exc}")
            return

        try:
            sock = _open_socket()
        except (OSError, OverflowError) as exc:
            ui.error(f"Cannot open UDP port {protocol.UDP_PORT}: {exc}")
            return

        _bcast_addr = bcast_addr
        _sock = sock
        _stop_event = threading.Event()
        _wake_event = threading.Event()
        with state.lock:
            _known_peers.clear()
        _threads = [
            threading.Thread(
                target=_broadcaster,
                args=(sock, bcast_addr, _stop_event, _wake_event),
                name="lanchat-udp-broadcaster",
                daemon=True,
            ),
            threading.Thread(
                target=_listener,
                args=(sock, _stop_event),
                name="lanchat-udp-listener",
                daemon=True,
            ),
        ]
        _started = True
        for thread in _threads:
            thread.start()

        ui.info(f"Broadcasting presence on UDP port {protocol.UDP_PORT}")


def stop() -> None:
    """Gui BYE 1 lan khi /quit, dong socket va dung 2 thread."""
    global _sock, _threads, _started

    with _lifecycle_lock:
        if not _started:
            return

        sock = _sock
        threads = _threads
        stop_event = _stop_event
        wake_event = _wake_event
        bcast_addr = _bcast_addr

        _started = False
        _sock = None
        _threads = []
        stop_event.set()
        wake_event.set()

        if sock is not None:
            _send_bye(sock, bcast_addr)
            try:
                sock.close()
            except OSError:
                pass

    current = threading.current_thread()
    for thread in threads:
        if thread is not current:
            thread.join(timeout=_JOIN_TIMEOUT)


def set_status(status: str) -> bool:
    """Doi trang thai; broadcast ngay o vong lap ke tiep.

    Tra ve False neu status khong hop le.
    """
    if status not in protocol.VALID_STATUSES:
        return False

    with state.lock:
        state.my_status = status
    _wake_event.set()
    return True


def get_status() -> str:
    """Trang thai hien tai cua minh (online/away)."""
    with state.lock:
        return state.my_status


def get_peers() -> list[state.Peer]:
    """Snapshot danh sach peer sap theo ten.

    Tra ve ban sao state.Peer de code goi khong doc phai object dang duoc
    listener cap nhat dong thoi. So thu tu trong /list = vi tri + 1.
    """
    with state.lock:
        peers = [replace(peer) for peer in state.peers.values()]
    peers.sort(key=lambda peer: peer.name.lower())
    return peers


def find_peer(name_or_number: str) -> Optional[state.Peer]:
    """'/chat Minh' hoac '/chat 2' -> state.Peer, hoac None neu khong co."""
    if not isinstance(name_or_number, str):
        return None

    query = name_or_number.strip()
    if not query:
        return None

    peers = get_peers()

    # Exact name wins, so a peer literally named "2" is still reachable.
    needle = query.lower()
    for peer in peers:
        if peer.name.lower() == needle:
            return peer

    if query.isascii() and query.isdigit():
        try:
            index = int(query)
        except ValueError:
            return None
        if 1 <= index <= len(peers):
            return peers[index - 1]
        return None

    return None


def find_known_peer(name: str) -> Optional[state.Peer]:
    """Tra ve Peer da thay gan nhat, ke ca peer da qua han UDP.

    Dung cho /send khi chat TCP van song nhung goi HELLO da bi mat. Tra ve
    ban sao de caller khong doc object dang duoc listener cap nhat.
    """
    if not isinstance(name, str):
        return None

    query = name.strip()
    if not query:
        return None

    with state.lock:
        peer = _known_peers.get(query)
        if peer is None:
            needle = query.lower()
            for candidate in _known_peers.values():
                if candidate.name.lower() == needle:
                    peer = candidate
                    break
        if peer is None:
            return None
        return replace(peer)


# --- socket / thread helpers ----------------------------------------------

def _open_socket():
    """Tao UDP socket da bind vao cong discovery. Caller chi can bat OSError."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

        if hasattr(socket, "SO_REUSEPORT"):        # Linux/macOS; Windows khong co
            try:
                sock.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_REUSEPORT"), 1)
            except (AttributeError, OSError):
                pass

        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind(("", protocol.UDP_PORT))
        sock.settimeout(_RECV_TIMEOUT)
        return sock
    except BaseException:
        try:
            sock.close()
        except OSError:
            pass
        raise


def _broadcaster(sock, bcast_addr, stop_event, wake_event) -> None:
    """Gui HELLO ngay lap tuc, sau do moi BROADCAST_INTERVAL giay."""
    next_send = 0.0
    send_error_reported = False

    while not stop_event.is_set():
        now = time.monotonic()
        if wake_event.is_set() or now >= next_send:
            wake_event.clear()
            try:
                _send_hello(sock, bcast_addr, stop_event)
            except (OSError, TypeError, ValueError) as exc:
                if not stop_event.is_set() and not send_error_reported:
                    ui.error(f"UDP broadcast failed: {exc}")
                    send_error_reported = True
            else:
                send_error_reported = False

            if stop_event.is_set():
                break
            next_send = time.monotonic() + protocol.BROADCAST_INTERVAL
            continue

        wait_time = max(0.0, next_send - time.monotonic())
        wake_event.wait(wait_time)


def _listener(sock, stop_event) -> None:
    """Nhan datagram, cap nhat peer list, va don peer qua han moi ~1 giay.

    Mot loi UDP tam thoi (vi du ICMP port unreachable tren Windows) khong
    duoc lam listener chet; chi stop_event moi dung duoc vong lap.
    """
    error_reported = False
    retry_delay = 0.1

    while not stop_event.is_set():
        try:
            data, addr = sock.recvfrom(_RECV_SIZE)
        except socket.timeout:
            _notify_expired()
            continue
        except OSError as exc:
            if stop_event.is_set():
                break
            if not error_reported:
                ui.error(f"UDP listener error (will retry): {exc}")
                error_reported = True
            if stop_event.wait(retry_delay):
                break
            retry_delay = min(1.0, retry_delay * 2)
            continue

        error_reported = False
        retry_delay = 0.1
        _handle_datagram(data, addr)
        _notify_expired()


def _send_hello(sock, bcast_addr, stop_event) -> None:
    with _send_lock:
        if stop_event.is_set():
            return
        with state.lock:
            name = state.my_name
            tcp_port = state.my_tcp_port
            status = state.my_status
        packet = protocol.make_hello(name, tcp_port, status)
        sock.sendto(packet, (bcast_addr, protocol.UDP_PORT))


def _send_bye(sock, bcast_addr) -> None:
    with _send_lock:
        with state.lock:
            name = state.my_name
            tcp_port = state.my_tcp_port
        try:
            packet = protocol.make_bye(name, tcp_port)
            sock.sendto(packet, (bcast_addr, protocol.UDP_PORT))
        except (OSError, TypeError, ValueError) as exc:
            ui.error(f"Could not send discovery BYE: {exc}")


# --- peer list helpers -----------------------------------------------------

def _handle_datagram(data, addr) -> None:
    parts = protocol.parse_udp(data)
    if parts is None:
        return

    now = time.time()

    if parts[0] == "HELLO":
        name, port_text, status = parts[1], parts[2], parts[3]
        tcp_port = int(port_text)

        with state.lock:
            if name == state.my_name and tcp_port == state.my_tcp_port:
                return

        peer, is_new = _upsert_peer(name, addr[0], tcp_port, status, now)
        if is_new:
            _on_online(peer)
        return

    if parts[0] == "BYE":
        name, port_text = parts[1], parts[2]
        peer = _remove_peer(name, int(port_text))
        if peer is not None:
            _on_offline(peer)


def _upsert_peer(name, ip, tcp_port, status, now):
    """Them/cap nhat peer. Tra ve (ban_sao_peer, is_new)."""
    with state.lock:
        peer = state.peers.get(name)
        if peer is None:
            peer = state.Peer(
                name=name,
                ip=ip,
                tcp_port=tcp_port,
                status=status,
                last_seen=now,
            )
            state.peers[name] = peer
            snapshot = replace(peer)
            _known_peers[name] = snapshot
            return snapshot, True

        peer.ip = ip
        peer.tcp_port = tcp_port
        peer.status = status
        peer.last_seen = now
        snapshot = replace(peer)
        _known_peers[name] = snapshot
        return snapshot, False


def _remove_peer(name, tcp_port):
    """Xoa peer neu dung ca ten va tcp_port. Tra ve ban sao hoac None."""
    with state.lock:
        peer = state.peers.get(name)
        removed = None
        if peer is not None and peer.tcp_port == tcp_port:
            del state.peers[name]
            removed = replace(peer)

        # BYE la tin hieu chu dong roi di; khong giu endpoint de /send
        # co tinh gui vao mot peer da tat. Van xu ly BYE den tre sau timeout.
        known = _known_peers.get(name)
        if known is not None and known.tcp_port == tcp_port:
            _known_peers.pop(name, None)

        return removed


def _expire_peers(now=None) -> list[state.Peer]:
    """Xoa peer im lang >= PEER_TIMEOUT giay, tra ve danh sach ban sao da xoa."""
    if now is None:
        now = time.time()

    with state.lock:
        expired = [
            replace(peer)
            for peer in state.peers.values()
            if now - peer.last_seen >= protocol.PEER_TIMEOUT
        ]
        for peer in expired:
            state.peers.pop(peer.name, None)

    return expired


def _notify_expired() -> None:
    for peer in _expire_peers():
        _on_offline(peer)


def _on_online(peer) -> None:
    ui.info(f"{peer.name} is online ({peer.ip})")


def _on_offline(peer) -> None:
    ui.info(f"{peer.name} went offline")
