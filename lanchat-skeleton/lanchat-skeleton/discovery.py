"""
discovery.py - NGUOI A
======================
2 thread UDP: broadcaster (gui HELLO moi 3 giay) va listener (nhan HELLO/BYE, cap nhat state.peers).
Them 1 viec dinh ky: xoa peer khong nghe thay qua 10 giay (co the lam ngay trong vong lap broadcaster).

Goi y (xem udp_broadcast_demo.py cua thay):
  - SO_REUSEADDR (+ SO_REUSEPORT neu co) TRUOC bind, SO_BROADCAST, bind(("", UDP_PORT))
  - Bo qua goi cua chinh minh bang cap (name, tcp_port), KHONG chi bang ten
    (tren 1 may, cac instance co cung IP).
  - IP cua peer lay tu `addr` cua recvfrom, khong tin IP trong goi.
  - Moi lan doc/ghi state.peers phai giu state.lock.
  - Goi on_online / on_offline NGOAI lock de tranh treo.
"""
import socket
import threading
import time

import protocol
import state
import ui

_bcast_addr = "255.255.255.255"
_sock = None


def start(bcast_addr: str = "255.255.255.255") -> None:
    """Tao socket UDP va chay 2 thread daemon. Doc state.my_name / my_tcp_port / my_status."""
    global _bcast_addr, _sock
    _bcast_addr = bcast_addr
    # TODO(A): tao _sock, start thread _broadcaster va _listener (daemon=True)
    ui.info(f"Broadcasting presence on UDP port {protocol.UDP_PORT}  (TODO: discovery chua lam)")


def stop() -> None:
    """Gui BYE 1 lan khi /quit."""
    # TODO(A)
    pass


def set_status(status: str) -> None:
    """Doi trang thai; lan broadcast ke tiep se mang trang thai moi."""
    with state.lock:
        state.my_status = status
    # TODO(A): (tuy chon) broadcast ngay 1 lan de nguoi khac thay lien


def get_peers() -> list:
    """Danh sach peer (state.Peer) sap theo ten. So thu tu trong /list = vi tri +1 trong list nay."""
    with state.lock:
        return sorted(state.peers.values(), key=lambda p: p.name.lower())


def find_peer(name_or_number: str):
    """'/chat Minh' hoac '/chat 2' -> state.Peer, hoac None neu khong co."""
    peers = get_peers()
    if name_or_number.isdigit():
        i = int(name_or_number) - 1
        return peers[i] if 0 <= i < len(peers) else None
    for p in peers:
        if p.name.lower() == name_or_number.lower():
            return p
    return None


def _on_online(peer) -> None:
    ui.info(f"{peer.name} is online ({peer.ip})")


def _on_offline(peer) -> None:
    ui.info(f"{peer.name} went offline")


def _broadcaster() -> None:
    # TODO(A): while state.running: sendto(make_hello(...)), xoa peer qua han, sleep 3
    pass


def _listener() -> None:
    # TODO(A): while state.running: recvfrom -> parse_udp -> them/cap nhat/xoa peer
    pass
