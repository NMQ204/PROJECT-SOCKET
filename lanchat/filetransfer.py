"""
lanchat/filetransfer.py - NGUOI A
=========================
Moi lan gui file = 1 thread rieng + 1 ket noi TCP rieng (khong dung chung ket noi chat),
nen chat khong bao gio bi chan boi file lon.

Ben gui:  connect -> HI|<my_name>|<my_port>|file -> FILE|<size>|<filename> -> du lieu tung khuc 64 KB
Ben nhan: chat.py doc frame HI, thay kind=file thi goi receive_file(sock, from_name)

Quy uoc:
  - Khong nap ca file vao bo nho: gui header bang send_frame(), sau do sendall() tung chunk.
  - Ben nhan ghi ra "<ten>.<uuid>.part" truoc; du byte moi os.replace() thanh file that.
    Ten .part duy nhat cho tung transfer de 2 file cung ten khong tron du lieu.
  - Moi loi giua chung (mat ket noi, file bi doi) deu phai xoa file .part.
  - Filename luon duoc basename() lai de khong ghi ra ngoai downloads/.
"""
import os
import posixpath
import shutil
import socket
import threading
import uuid

from . import protocol
from . import state
from . import ui

CHUNK = 64 * 1024
DOWNLOAD_DIR = "downloads"
MAX_FILE_SIZE = 2 * 1024 * 1024 * 1024       # 2 GiB, tranh bi chiem day dia

_CONNECT_TIMEOUT = 5.0
_SEND_TIMEOUT = 60.0                          # giay khong gui duoc byte nao
_RECV_TIMEOUT = 60.0                          # giay khong nhan duoc byte nao (vd rot Wi-Fi)
_MAX_SIZE_DIGITS = 20
_MAX_FILENAME_BYTES = 255

_WINDOWS_RESERVED_NAMES = frozenset(
    ["CON", "PRN", "AUX", "NUL"]
    + [f"COM{i}" for i in range(1, 10)]
    + [f"LPT{i}" for i in range(1, 10)]
)
_WINDOWS_INVALID_CHARS = frozenset('<>:"/\\|?*')


# --- public API ------------------------------------------------------------

def send_file(peer, path: str) -> None:
    """Goi tu lenh /send. Tra ve NGAY, viec gui chay trong thread rieng.

    peer: state.Peer cua partner hien tai.
    """
    if peer is None:
        ui.error("No chat partner to send the file to")
        return

    try:
        exists = os.path.isfile(path)
    except (OSError, TypeError, ValueError):
        exists = False
    if not exists:
        ui.error(f"File not found: {path}")
        return

    try:
        size = os.path.getsize(path)
    except (OSError, TypeError, ValueError):
        ui.error(f"File not found: {path}")
        return
    if size > MAX_FILE_SIZE:
        ui.error(
            f"File too large: {_human_size(size)} "
            f"(limit {_human_size(MAX_FILE_SIZE)})"
        )
        return

    try:
        filename = _safe_basename(path)
    except (TypeError, ValueError) as exc:
        ui.error(f"Invalid filename '{path}': {exc}")
        return

    peer_name = getattr(peer, "name", "?")
    thread = threading.Thread(
        target=_send_worker,
        args=(peer, path, filename),
        name=f"lanchat-file-sender-{peer_name}",
        daemon=True,
    )
    thread.start()


def receive_file(sock, from_name: str) -> None:
    """Chay trong thread receiver cua ket noi kind=file (do chat.py tao).

    Doc header FILE|<size>|<filename>, luu vao downloads/<basename>.
    Ghi ra file '.part' truoc, du byte moi doi ten; loi giua chung -> xoa file '.part'.
    """
    part_path = None
    try:
        # Neu ben gui mat mang dot ngot (khong co FIN/RST), recv() se cho mai
        # mai va file .part khong bao gio bi xoa. Timeout dai de van chiu duoc
        # mang cham, nhung khong treo vinh vien.
        sock.settimeout(_RECV_TIMEOUT)
        header = protocol.recv_header(sock)
        if not header:
            ui.error(
                f"File transfer from {from_name} failed: "
                "connection closed before FILE header"
            )
            return

        if len(header) != 3 or header[0] != "FILE":
            ui.error(f"Invalid FILE header from {from_name}: {header!r}")
            return

        size = _parse_size(header[1])
        filename = _safe_basename(header[2])

        try:
            os.makedirs(DOWNLOAD_DIR, exist_ok=True)
        except OSError as exc:
            ui.error(f"Cannot create download folder '{DOWNLOAD_DIR}': {exc}")
            return

        try:
            free = shutil.disk_usage(DOWNLOAD_DIR).free
        except OSError:
            free = None
        if free is not None and size > free:
            raise OSError(
                f"not enough free disk space "
                f"(need {_human_size(size)}, have {_human_size(free)})"
            )

        target_path = os.path.join(DOWNLOAD_DIR, filename)
        part_path = _make_part_path(target_path)
        label = f"Receiving {filename}"
        next_report = 10
        received = 0

        ui.info(f"Receiving {filename} ({_human_size(size)}) from {from_name}")

        with open(part_path, "wb") as file_obj:
            while received < size:
                chunk = sock.recv(min(CHUNK, size - received))
                if not chunk:
                    raise ConnectionError(
                        f"connection closed after {received} of {size} bytes"
                    )
                file_obj.write(chunk)
                received += len(chunk)
                next_report = _report_progress(
                    label, received, size, next_report
                )

        _report_progress(label, received, size, next_report)

        # Chi doi ten khi da nhan du byte. Neu loi truoc do, file that (neu co)
        # van duoc giu nguyen, chi file .part bi xoa.
        os.replace(part_path, target_path)
        part_path = None
        ui.info(f"Saved {filename} to {DOWNLOAD_DIR}/")

    except Exception as exc:  # noqa: BLE001 - worker thread khong duoc crash
        ui.error(f"File transfer from {from_name} failed: {exc}")
    finally:
        if part_path is not None:
            try:
                os.remove(part_path)
            except FileNotFoundError:
                pass
            except OSError:
                pass

        try:
            sock.close()
        except OSError:
            pass


# --- sender ----------------------------------------------------------------

def _send_worker(peer, path: str, filename: str) -> None:
    """Thread gui file. Khong duoc de exception thoat ra ngoai thread."""
    sock = None
    try:
        size = os.path.getsize(path)

        with state.lock:
            my_name = state.my_name
            my_tcp_port = state.my_tcp_port

        sock = socket.create_connection(
            (peer.ip, peer.tcp_port), timeout=_CONNECT_TIMEOUT
        )
        # Timeout 5s chi de connect. Sau do dung timeout dai de mot peer
        # ngung doc khong lam thread gui treo vinh vien.
        sock.settimeout(_SEND_TIMEOUT)

        protocol.send_frame(sock, f"HI|{my_name}|{my_tcp_port}|file")
        protocol.send_frame(sock, f"FILE|{size}|{filename}")

        ui.info(
            f"Sending {filename} ({_human_size(size)}) to {peer.name}"
        )

        label = f"Sending {filename}"
        next_report = 10
        sent = 0

        with open(path, "rb") as file_obj:
            while sent < size:
                chunk = file_obj.read(min(CHUNK, size - sent))
                if not chunk:
                    raise OSError("file changed or became shorter while sending")
                sock.sendall(chunk)
                sent += len(chunk)
                next_report = _report_progress(label, sent, size, next_report)

        _report_progress(label, sent, size, next_report)
        ui.info(f"Sent {filename} to {peer.name}")

    except Exception as exc:  # noqa: BLE001 - worker thread khong duoc crash
        ui.error(f"Failed to send {filename}: {exc}")
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


# --- helpers ---------------------------------------------------------------

def _parse_size(text: str) -> int:
    """Parse size tu FILE header, tu choi so am/khong phai ASCII/qua dai."""
    if not isinstance(text, str):
        raise ValueError("file size must be text")
    if not text.isascii() or not text.isdigit():
        raise ValueError(f"invalid file size {text!r}")
    if len(text) > _MAX_SIZE_DIGITS:
        raise ValueError("file size is too large")
    size = int(text)
    if size > MAX_FILE_SIZE:
        raise ValueError(
            f"file size exceeds limit ({MAX_FILE_SIZE} bytes)"
        )
    return size


def _make_part_path(target_path: str) -> str:
    """Tra ve duong dan .part duy nhat cho tung transfer.

    Neu 2 peer cung gui mot ten file, moi transfer ghi vao mot file tam rieng;
    os.replace() sau do chi chon ra mot ban hoan chinh, khong tron byte.
    """
    return f"{target_path}.{uuid.uuid4().hex}.part"


def _safe_basename(filename: str) -> str:
    """Lay basename, chan path traversal va ten nguy hiem tren Windows."""
    if not isinstance(filename, str):
        raise TypeError("filename must be str")

    # Treat both '/' and '\\' as path separators so a Windows-style path
    # cannot escape downloads/ when this code runs on Linux. Use posixpath
    # so a drive-looking prefix ("a:b") is not silently reduced to "b"
    # before the colon/ADS check below.
    base = posixpath.basename(filename.replace("\\", "/"))

    if not base or base in (".", ".."):
        raise ValueError("empty filename")
    if any(ord(char) < 32 or 0x7F <= ord(char) <= 0x9F for char in base):
        raise ValueError("filename contains control characters")
    if "|" in base:
        raise ValueError("filename must not contain '|'")
    if any(char in _WINDOWS_INVALID_CHARS for char in base):
        raise ValueError("filename contains characters not allowed on Windows")
    if base != base.strip():
        raise ValueError("filename must not start/end with whitespace")
    if base != base.rstrip(" ."):
        raise ValueError("filename must not end with a dot or space")

    stem = base.split(".", 1)[0].rstrip(" ").upper()
    if stem in _WINDOWS_RESERVED_NAMES:
        raise ValueError(f"'{base}' is a reserved Windows filename")

    if len(base.encode("utf-8")) > _MAX_FILENAME_BYTES:
        raise ValueError("filename is too long")

    return base


def _human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


def _report_progress(label: str, processed: int, total: int, next_report: int) -> int:
    """Bao tien do tai moc 10, 20, ..., 100%.

    Voi file nho, mot chunk co the nhay qua nhieu moc: chi bao moc cao nhat
    da dat de khong spam man hinh. File rong bao 100% mot lan.
    Tra ve moc tiep theo can bao.
    """
    if total <= 0:
        if next_report <= 100:
            ui.progress(label, 100)
            return 101
        return next_report

    percent = min(100, (processed * 100) // total)
    if percent >= next_report:
        milestone = min(100, (percent // 10) * 10)
        ui.progress(label, milestone)
        return milestone + 10
    return next_report
