"""
test_filetransfer.py - test cho filetransfer.py (NGUOI A)

Chay:
    python -m unittest -v tests.test_filetransfer
    # hoac toan bo
    python -m unittest discover -v

Test nay dung mot TCP listener gia thay cho chat.py cua B:
listener doc frame HI, thay kind=file thi goi receive_file().
"""
import hashlib
import os
import socket
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager

from lanchat import filetransfer
from lanchat import protocol
from lanchat import state

TIMEOUT = 10.0


class FakeUI:
    def __init__(self):
        self._lock = threading.Lock()
        self._infos = []
        self._errors = []
        self._progress = []

    def info(self, text):
        with self._lock:
            self._infos.append(text)

    def error(self, text):
        with self._lock:
            self._errors.append(text)

    def show(self, text):
        with self._lock:
            self._infos.append(text)

    def progress(self, label, percent):
        with self._lock:
            self._progress.append((label, percent))

    def infos(self):
        with self._lock:
            return list(self._infos)

    def errors(self):
        with self._lock:
            return list(self._errors)

    def progress_items(self):
        with self._lock:
            return list(self._progress)


def wait_for(predicate, timeout=TIMEOUT):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


@contextmanager
def stream_pair():
    """socketpair, fallback sang TCP localhost tren he thong khong co socketpair."""
    try:
        left, right = socket.socketpair()
    except (AttributeError, OSError):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        try:
            left = socket.create_connection(listener.getsockname(), timeout=TIMEOUT)
            right, _ = listener.accept()
        finally:
            listener.close()

    for sock in (left, right):
        sock.settimeout(TIMEOUT)
    try:
        yield left, right
    finally:
        for sock in (left, right):
            try:
                sock.close()
            except OSError:
                pass


class FileTransferTestBase(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.downloads_dir = os.path.join(self.tmp.name, "downloads")
        self.source_dir = os.path.join(self.tmp.name, "source")
        os.makedirs(self.source_dir)

        self.fake_ui = FakeUI()
        self._old_ui = filetransfer.ui
        self._old_download_dir = filetransfer.DOWNLOAD_DIR
        filetransfer.ui = self.fake_ui
        filetransfer.DOWNLOAD_DIR = self.downloads_dir

        with state.lock:
            self._old_name = state.my_name
            self._old_port = state.my_tcp_port
            state.my_name = "Me"
            state.my_tcp_port = 5000

    def tearDown(self):
        filetransfer.ui = self._old_ui
        filetransfer.DOWNLOAD_DIR = self._old_download_dir
        with state.lock:
            state.my_name = self._old_name
            state.my_tcp_port = self._old_port

    def _source_file(self, filename, data):
        path = os.path.join(self.source_dir, filename)
        with open(path, "wb") as file_obj:
            file_obj.write(data)
        return path

    def _peer(self, port):
        return state.Peer(
            name="Minh",
            ip="127.0.0.1",
            tcp_port=port,
            status="online",
            last_seen=time.time(),
        )

    def _start_file_server(self):
        """Listener gia lap chat.py: doc HI, sau do goi receive_file."""
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(TIMEOUT)
        port = listener.getsockname()[1]

        result = {}
        errors = []
        done = threading.Event()

        def serve():
            conn = None
            try:
                conn, _ = listener.accept()
                conn.settimeout(TIMEOUT)
                header = protocol.recv_header(conn)
                result["hi"] = header
                if not header or len(header) != 4 or header[0] != "HI":
                    raise ConnectionError(f"bad HI header: {header!r}")
                if header[3] != "file":
                    raise ConnectionError(f"unexpected kind: {header[3]!r}")
                result["from_name"] = header[1]
                filetransfer.receive_file(conn, header[1])
            except BaseException as exc:  # noqa: BLE001 - dua loi ve test thread
                errors.append(exc)
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except OSError:
                        pass
                try:
                    listener.close()
                except OSError:
                    pass
                done.set()

        thread = threading.Thread(target=serve, name="fake-file-acceptor", daemon=True)
        thread.start()
        return port, done, result, errors

    def _receive_raw(self, raw: bytes):
        """Gui raw bytes vao 1 dau socket, chay receive_file o dau kia."""
        with stream_pair() as (client, server):
            client.sendall(raw)
            client.shutdown(socket.SHUT_WR)
            filetransfer.receive_file(server, "Minh")

    def _downloaded_files(self):
        if not os.path.isdir(self.downloads_dir):
            return []
        return sorted(os.listdir(self.downloads_dir))


class SendReceiveTests(FileTransferTestBase):

    def test_send_and_receive_large_file_with_progress(self):
        data = os.urandom(filetransfer.CHUNK * 16 + 123)
        filename = "tài liệu.bin"
        source = self._source_file(filename, data)

        port, done, result, errors = self._start_file_server()
        peer = self._peer(port)

        filetransfer.send_file(peer, source)

        self.assertTrue(done.wait(TIMEOUT), "receiver did not finish")
        self.assertTrue(
            wait_for(lambda: any("Sent " in line for line in self.fake_ui.infos())),
            f"no Sent message: {self.fake_ui.infos()!r}",
        )
        self.assertEqual(errors, [])
        self.assertEqual(result.get("hi"), ["HI", "Me", "5000", "file"])
        self.assertEqual(result.get("from_name"), "Me")

        target = os.path.join(self.downloads_dir, filename)
        self.assertTrue(os.path.isfile(target))
        with open(target, "rb") as file_obj:
            self.assertEqual(file_obj.read(), data)

        sender_pcts = {
            percent
            for label, percent in self.fake_ui.progress_items()
            if label.startswith("Sending ")
        }
        receiver_pcts = {
            percent
            for label, percent in self.fake_ui.progress_items()
            if label.startswith("Receiving ")
        }
        expected = set(range(10, 101, 10))
        self.assertTrue(expected.issubset(sender_pcts), sender_pcts)
        self.assertTrue(expected.issubset(receiver_pcts), receiver_pcts)
        self.assertEqual(self.fake_ui.errors(), [])

    def test_empty_file(self):
        filename = "empty.txt"
        source = self._source_file(filename, b"")

        port, done, result, errors = self._start_file_server()
        filetransfer.send_file(self._peer(port), source)

        self.assertTrue(done.wait(TIMEOUT))
        self.assertEqual(errors, [])
        self.assertEqual(result.get("hi"), ["HI", "Me", "5000", "file"])

        target = os.path.join(self.downloads_dir, filename)
        self.assertTrue(os.path.isfile(target))
        self.assertEqual(os.path.getsize(target), 0)

        sender_pcts = [
            percent
            for label, percent in self.fake_ui.progress_items()
            if label.startswith("Sending ")
        ]
        receiver_pcts = [
            percent
            for label, percent in self.fake_ui.progress_items()
            if label.startswith("Receiving ")
        ]
        self.assertEqual(sender_pcts, [100])
        self.assertEqual(receiver_pcts, [100])

    def test_small_file_does_not_spam_every_progress_milestone(self):
        source = self._source_file("small.txt", b"hello")

        port, done, _, errors = self._start_file_server()
        filetransfer.send_file(self._peer(port), source)

        self.assertTrue(done.wait(TIMEOUT))
        self.assertEqual(errors, [])

        sender_pcts = [
            percent
            for label, percent in self.fake_ui.progress_items()
            if label.startswith("Sending ")
        ]
        self.assertEqual(sender_pcts, [100])

    def test_missing_file_is_reported_before_starting_thread(self):
        filetransfer.send_file(self._peer(5001), os.path.join(self.tmp.name, "nope.txt"))
        self.assertTrue(
            any("File not found" in line for line in self.fake_ui.errors())
        )

    def test_invalid_filename_is_rejected_before_starting_thread(self):
        if os.name == "nt":
            self.skipTest("Windows does not allow '|' in filenames")
        source = self._source_file("bad|name.txt", b"data")
        filetransfer.send_file(self._peer(5001), source)
        self.assertTrue(
            any("Invalid filename" in line for line in self.fake_ui.errors())
        )

    def test_connect_failure_is_reported(self):
        # Giu mot cong da bind nhung khong listen de connect bi tu choi.
        placeholder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        placeholder.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        placeholder.bind(("127.0.0.1", 0))
        port = placeholder.getsockname()[1]
        self.addCleanup(placeholder.close)

        source = self._source_file("x.txt", b"data")
        filetransfer.send_file(self._peer(port), source)

        self.assertTrue(
            wait_for(
                lambda: any("Failed to send" in line for line in self.fake_ui.errors()),
                timeout=6.0,
            ),
            f"errors: {self.fake_ui.errors()!r}",
        )


class ReceiveTests(FileTransferTestBase):

    def test_path_traversal_is_neutralized(self):
        payload = b"hello"
        raw = f"FILE|{len(payload)}|../../evil.txt\n".encode("utf-8") + payload
        self._receive_raw(raw)

        target = os.path.join(self.downloads_dir, "evil.txt")
        self.assertTrue(os.path.isfile(target))
        with open(target, "rb") as file_obj:
            self.assertEqual(file_obj.read(), payload)
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "evil.txt")))
        self.assertEqual(self.fake_ui.errors(), [])

    def test_windows_style_path_traversal_is_neutralized(self):
        payload = b"hello"
        raw = f"FILE|{len(payload)}|..\\..\\evil2.txt\n".encode("utf-8") + payload
        self._receive_raw(raw)

        target = os.path.join(self.downloads_dir, "evil2.txt")
        self.assertTrue(os.path.isfile(target))
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "evil2.txt")))
        self.assertEqual(self.fake_ui.errors(), [])

    def test_interrupted_receive_removes_partial_file(self):
        raw = b"FILE|10|partial.bin\nabc"
        self._receive_raw(raw)

        self.assertEqual(self._downloaded_files(), [])
        self.assertTrue(
            any("failed" in line.lower() for line in self.fake_ui.errors()),
            self.fake_ui.errors(),
        )
        self.assertTrue(
            any("3 of 10" in line for line in self.fake_ui.errors()),
            self.fake_ui.errors(),
        )

    def test_malformed_headers_are_rejected_without_leaving_files(self):
        bad_frames = [
            b"MSG|5\nhello",
            b"FILE|abc|name.txt\n",
            b"FILE|5\nhello",
            b"FILE|5|name.txt|extra\nhello",
            b"FILE|" + b"9" * 5000 + b"|name.txt\n",
        ]

        for raw in bad_frames:
            with self.subTest(raw=raw[:30]):
                errors_before = len(self.fake_ui.errors())
                self._receive_raw(raw)
                self.assertGreater(len(self.fake_ui.errors()), errors_before)
                self.assertEqual(self._downloaded_files(), [])

    def test_closed_connection_before_header_is_rejected(self):
        with stream_pair() as (client, server):
            client.close()
            filetransfer.receive_file(server, "Minh")

        self.assertEqual(self._downloaded_files(), [])
        self.assertTrue(
            any("before FILE header" in line for line in self.fake_ui.errors())
        )

    def test_concurrent_same_filename_transfers_do_not_mix(self):
        payloads = [
            b"A" * (filetransfer.CHUNK * 2 + 1),
            b"B" * (filetransfer.CHUNK * 3 + 7),
        ]
        send_errors = []

        with stream_pair() as (client1, server1), \
                stream_pair() as (client2, server2):
            def receive(server):
                filetransfer.receive_file(server, "Minh")

            receivers = [
                threading.Thread(target=receive, args=(server,), daemon=True)
                for server in (server1, server2)
            ]
            for thread in receivers:
                thread.start()

            barrier = threading.Barrier(2)

            def send(client, payload):
                try:
                    barrier.wait(timeout=TIMEOUT)
                    client.sendall(
                        f"FILE|{len(payload)}|same.bin\n".encode("utf-8")
                    )
                    client.sendall(payload)
                    client.shutdown(socket.SHUT_WR)
                except BaseException as exc:  # noqa: BLE001 - dua loi ve test
                    send_errors.append(exc)

            senders = [
                threading.Thread(
                    target=send,
                    args=(client, payload),
                    daemon=True,
                )
                for client, payload in (
                    (client1, payloads[0]),
                    (client2, payloads[1]),
                )
            ]
            for thread in senders:
                thread.start()

            for thread in senders + receivers:
                thread.join(TIMEOUT)
            self.assertFalse(
                any(thread.is_alive() for thread in senders + receivers)
            )

        self.assertEqual(send_errors, [])
        self.assertEqual(self.fake_ui.errors(), [])
        self.assertEqual(self._downloaded_files(), ["same.bin"])

        with open(os.path.join(self.downloads_dir, "same.bin"), "rb") as file_obj:
            data = file_obj.read()
        self.assertIn(data, payloads)


class HelperTests(FileTransferTestBase):

    def test_safe_basename(self):
        self.assertEqual(filetransfer._safe_basename("../../etc/passwd"), "passwd")
        self.assertEqual(filetransfer._safe_basename("..\\..\\x.txt"), "x.txt")
        self.assertEqual(filetransfer._safe_basename("normal file.txt"), "normal file.txt")

        for bad in (
            "", ".", "..", "a|b", "a\nb", "a\rb", "a\x00b",
            "a:b", "a?b", "a*b", "a<b", "a>b", 'a"b',
            "CON", "nul.txt", "COM1.log", "LPT9", "a.", "a ",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    filetransfer._safe_basename(bad)

    def test_make_part_path_is_unique(self):
        target = os.path.join(self.downloads_dir, "same.txt")
        paths = {filetransfer._make_part_path(target) for _ in range(20)}
        self.assertEqual(len(paths), 20)
        for path in paths:
            self.assertTrue(path.startswith(target), path)
            self.assertTrue(path.endswith(".part"), path)

    def test_parse_size(self):
        self.assertEqual(filetransfer._parse_size("0"), 0)
        self.assertEqual(filetransfer._parse_size("123"), 123)
        self.assertEqual(filetransfer._parse_size("0005"), 5)
        self.assertEqual(
            filetransfer._parse_size(str(filetransfer.MAX_FILE_SIZE)),
            filetransfer.MAX_FILE_SIZE,
        )

        for bad in (
            "", "-1", "+1", "1.5", "abc", "１２３", "9" * 21,
            str(filetransfer.MAX_FILE_SIZE + 1),
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    filetransfer._parse_size(bad)

    def test_report_progress_milestones(self):
        self.fake_ui.progress_items()
        next_report = 10

        next_report = filetransfer._report_progress("x", 5, 100, next_report)
        self.assertEqual(next_report, 10)
        self.assertEqual(self.fake_ui.progress_items(), [])

        next_report = filetransfer._report_progress("x", 10, 100, next_report)
        self.assertEqual(next_report, 20)
        self.assertEqual(self.fake_ui.progress_items(), [("x", 10)])

        next_report = filetransfer._report_progress("x", 35, 100, next_report)
        self.assertEqual(next_report, 40)
        self.assertEqual(self.fake_ui.progress_items(), [("x", 10), ("x", 30)])

        next_report = filetransfer._report_progress("x", 100, 100, next_report)
        self.assertEqual(next_report, 110)
        self.assertEqual(self.fake_ui.progress_items()[-1], ("x", 100))

    def test_report_progress_empty_file(self):
        next_report = filetransfer._report_progress("x", 0, 0, 10)
        self.assertEqual(next_report, 101)
        self.assertEqual(self.fake_ui.progress_items(), [("x", 100)])

    def test_human_size(self):
        self.assertEqual(filetransfer._human_size(0), "0 B")
        self.assertEqual(filetransfer._human_size(1023), "1023 B")
        self.assertEqual(filetransfer._human_size(1024), "1.0 KB")
        self.assertEqual(filetransfer._human_size(1024 * 1024), "1.0 MB")


if __name__ == "__main__":
    unittest.main(verbosity=2)
