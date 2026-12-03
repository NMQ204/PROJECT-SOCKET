"""
filetransfer.py - NGUOI A
=========================
Moi lan gui file = 1 thread rieng + 1 ket noi TCP rieng (khong dung chung ket noi chat),
nen chat khong bao gio bi chan boi file lon.

Ben gui:  connect -> HI|<my_name>|<my_port>|file -> FILE|<size>|<filename> -> du lieu tung khuc 64 KB
Ben nhan: chat.py doc frame HI, thay kind=file thi goi receive_file(sock, from_name)
"""
import os
import threading

import protocol
import state
import ui

CHUNK = 64 * 1024
DOWNLOAD_DIR = "downloads"


def send_file(peer, path: str) -> None:
    """Goi tu lenh /send. Tra ve NGAY, viec gui chay trong thread rieng.

    peer: state.Peer cua partner hien tai.
    """
    if not os.path.isfile(path):
        ui.error(f"File not found: {path}")
        return
    threading.Thread(target=_send_worker, args=(peer, path), daemon=True).start()


def _send_worker(peer, path: str) -> None:
    # TODO(A):
    #   1. socket.create_connection((peer.ip, peer.tcp_port), timeout=5)
    #   2. send_frame HI|...|file, send_frame FILE|size|basename (payload rong)
    #   3. doc file tung CHUNK, sendall, goi ui.progress moi khi qua moc 10%
    #   4. loi (OSError) -> ui.error, dong socket
    ui.error("send_file: TODO(A)")


def receive_file(sock, from_name: str) -> None:
    """Chay trong thread receiver cua ket noi kind=file (do chat.py tao).

    Doc header FILE|<size>|<filename>, luu vao downloads/<basename>.
    Ghi ra file '.part' truoc, du byte moi doi ten; loi giua chung -> xoa file '.part'.
    """
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    # TODO(A): nho dung os.path.basename(filename) de khong ghi ra ngoai downloads/
    ui.error("receive_file: TODO(A)")
    sock.close()
