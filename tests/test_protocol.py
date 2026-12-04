"""
test_protocol.py - test cho protocol.py (NGUOI A)

Chay:
    python -m unittest -v tests.test_protocol
    # hoac
    python -m unittest discover -v

Khong can cai them thu vien. Test dung socketpair (nhanh, Unix) va tu fallback
sang TCP localhost de chay duoc ca tren Windows.
"""
import socket
import threading
import unittest
from contextlib import contextmanager

from lanchat import protocol

TIMEOUT = 3.0


def _tcp_pair():
    """Tao 2 dau cua 1 ket noi TCP localhost (fallback khi khong co socketpair)."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    try:
        client = socket.create_connection(listener.getsockname(), timeout=TIMEOUT)
        server, _ = listener.accept()
    finally:
        listener.close()
    return client, server


@contextmanager
def stream_pair():
    try:
        left, right = socket.socketpair()
    except (AttributeError, OSError):
        left, right = _tcp_pair()

    for sock in (left, right):
        sock.settimeout(TIMEOUT)
        if sock.family == socket.AF_INET:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    try:
        yield left, right
    finally:
        for sock in (left, right):
            try:
                sock.close()
            except OSError:
                pass


class FramingTests(unittest.TestCase):

    def test_send_recv_msg_unicode_uses_byte_length(self):
        text = "Xin chào Minh 👋"
        data = text.encode("utf-8")
        self.assertNotEqual(len(data), len(text))

        with stream_pair() as (sender, receiver):
            protocol.send_frame(sender, f"MSG|{len(data)}", data)

            header = protocol.recv_header(receiver)
            self.assertEqual(header, ["MSG", str(len(data))])
            self.assertEqual(protocol.recv_exact(receiver, int(header[1])), data)

    def test_non_ascii_header_field(self):
        filename = "tài liệu thuyết trình.pdf"
        payload = b"binary\x00data"

        with stream_pair() as (sender, receiver):
            protocol.send_frame(sender, f"FILE|{len(payload)}|{filename}", payload)

            header = protocol.recv_header(receiver)
            self.assertEqual(header, ["FILE", str(len(payload)), filename])
            self.assertEqual(protocol.recv_exact(receiver, int(header[1])), payload)

    def test_header_and_payload_arrive_in_fragments(self):
        fragments = [
            b"M", b"S", b"G", b"|", b"1", b"1", b"\n",
            b"he", b"llo", b" ", b"wor", b"ld",
        ]

        with stream_pair() as (sender, receiver):
            for fragment in fragments:
                sender.sendall(fragment)

            header = protocol.recv_header(receiver)
            self.assertEqual(header, ["MSG", "11"])
            self.assertEqual(protocol.recv_exact(receiver, 11), b"hello world")

    def test_multiple_frames_in_one_stream(self):
        messages = ["one", "hai", "ba 🚀"]

        with stream_pair() as (sender, receiver):
            for text in messages:
                data = text.encode("utf-8")
                protocol.send_frame(sender, f"MSG|{len(data)}", data)

            for text in messages:
                header = protocol.recv_header(receiver)
                self.assertEqual(header[0], "MSG")
                data = protocol.recv_exact(receiver, int(header[1]))
                self.assertEqual(data.decode("utf-8"), text)

    def test_empty_payload(self):
        with stream_pair() as (sender, receiver):
            protocol.send_frame(sender, "MSG|0")
            self.assertEqual(protocol.recv_header(receiver), ["MSG", "0"])
            self.assertEqual(protocol.recv_exact(receiver, 0), b"")

    def test_large_payload_recv_exact_loops(self):
        payload = bytes(range(256)) * 1000  # 256000 byte
        sender_errors = []

        def send():
            try:
                protocol.send_frame(sender, f"MSG|{len(payload)}", payload)
            except BaseException as exc:  # noqa: BLE001 - dua loi ve test thread
                sender_errors.append(exc)

        with stream_pair() as (sender, receiver):
            thread = threading.Thread(target=send, daemon=True)
            thread.start()

            header = protocol.recv_header(receiver)
            self.assertEqual(header, ["MSG", str(len(payload))])
            self.assertEqual(protocol.recv_exact(receiver, len(payload)), payload)

            thread.join(TIMEOUT)
            self.assertFalse(thread.is_alive())
            self.assertEqual(sender_errors, [])

    def test_recv_header_eof_at_boundary_returns_empty_list(self):
        with stream_pair() as (sender, receiver):
            sender.close()
            self.assertEqual(protocol.recv_header(receiver), [])

    def test_recv_header_eof_mid_header_raises_connection_error(self):
        with stream_pair() as (sender, receiver):
            sender.sendall(b"MSG|1")
            sender.close()
            with self.assertRaises(ConnectionError):
                protocol.recv_header(receiver)

    def test_recv_exact_eof_mid_payload_raises_connection_error(self):
        with stream_pair() as (sender, receiver):
            protocol.send_frame(sender, "MSG|10", b"abc")
            sender.close()
            self.assertEqual(protocol.recv_header(receiver), ["MSG", "10"])
            with self.assertRaises(ConnectionError) as ctx:
                protocol.recv_exact(receiver, 10)
            self.assertIn("3 of 10", str(ctx.exception))

    def test_recv_header_too_long_raises_value_error(self):
        with stream_pair() as (sender, receiver):
            sender.sendall(b"X" * (protocol.MAX_HEADER + 1))
            with self.assertRaises(ValueError):
                protocol.recv_header(receiver)

    def test_recv_header_at_limit_is_allowed(self):
        header = "A" * protocol.MAX_HEADER
        with stream_pair() as (sender, receiver):
            protocol.send_frame(sender, header)
            self.assertEqual(protocol.recv_header(receiver), [header])

    def test_recv_header_custom_max_len(self):
        with stream_pair() as (sender, receiver):
            sender.sendall(b"12345\n")
            self.assertEqual(protocol.recv_header(receiver, max_len=5), ["12345"])

        with stream_pair() as (sender, receiver):
            sender.sendall(b"123456\n")
            with self.assertRaises(ValueError):
                protocol.recv_header(receiver, max_len=5)

    def test_empty_header_raises_value_error(self):
        with stream_pair() as (sender, receiver):
            sender.sendall(b"\n")
            with self.assertRaises(ValueError):
                protocol.recv_header(receiver)

    def test_crlf_header_is_accepted(self):
        with stream_pair() as (sender, receiver):
            sender.sendall(b"BYE\r\n")
            self.assertEqual(protocol.recv_header(receiver), ["BYE"])

    def test_invalid_utf8_header_raises_value_error(self):
        with stream_pair() as (sender, receiver):
            sender.sendall(b"\xff\n")
            with self.assertRaises(ValueError):
                protocol.recv_header(receiver)

    def test_send_frame_rejects_bad_header_and_payload(self):
        with stream_pair() as (sender, _):
            with self.assertRaises(ValueError):
                protocol.send_frame(sender, "")
            with self.assertRaises(ValueError):
                protocol.send_frame(sender, "MSG|1\n")
            with self.assertRaises(ValueError):
                protocol.send_frame(sender, "MSG|1\r")
            with self.assertRaises(ValueError):
                protocol.send_frame(sender, "A" * (protocol.MAX_HEADER + 1))
            with self.assertRaises(TypeError):
                protocol.send_frame(sender, "MSG|1", "not-bytes")
            with self.assertRaises(TypeError):
                protocol.send_frame(sender, b"MSG|1")

    def test_recv_exact_zero_and_invalid_args(self):
        with stream_pair() as (_, receiver):
            self.assertEqual(protocol.recv_exact(receiver, 0), b"")
            with self.assertRaises(ValueError):
                protocol.recv_exact(receiver, -1)
            with self.assertRaises(TypeError):
                protocol.recv_exact(receiver, "3")

    def test_real_tcp_stream(self):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(TIMEOUT)

        received = {}
        errors = []
        port = listener.getsockname()[1]

        def serve():
            try:
                conn, _ = listener.accept()
                with conn:
                    conn.settimeout(TIMEOUT)
                    header = protocol.recv_header(conn)
                    received["header"] = header
                    received["payload"] = protocol.recv_exact(conn, int(header[1]))
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        try:
            text = "hello over TCP"
            data = text.encode("utf-8")
            with socket.create_connection(("127.0.0.1", port), timeout=TIMEOUT) as client:
                protocol.send_frame(client, f"MSG|{len(data)}", data)

            # Doi server doc xong truoc khi dong listener; dong som co the
            # lam accept() trong thread server nem EBADF (test flaky).
            thread.join(TIMEOUT)
        finally:
            listener.close()

        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(received.get("header"), ["MSG", str(len(data))])
        self.assertEqual(received.get("payload"), data)


class UdpHelperTests(unittest.TestCase):

    def test_hello_roundtrip(self):
        data = protocol.make_hello("Quang", 5000, "online")
        self.assertEqual(data, b"HELLO|Quang|5000|online")
        self.assertEqual(
            protocol.parse_udp(data),
            ["HELLO", "Quang", "5000", "online"],
        )

        away = protocol.make_hello("Lan", 6000, "away")
        self.assertEqual(protocol.parse_udp(away)[3], "away")

    def test_bye_roundtrip(self):
        data = protocol.make_bye("Minh", 5002)
        self.assertEqual(data, b"BYE|Minh|5002")
        self.assertEqual(protocol.parse_udp(data), ["BYE", "Minh", "5002"])

    def test_parse_udp_rejects_malformed_packets(self):
        bad_packets = [
            b"",
            b"HELLO",
            b"HELLO|Quang",
            b"HELLO|Quang|5000",
            b"HELLO|Quang|5000|online|extra",
            b"HELLO|Quang|0|online",
            b"HELLO|Quang|65536|online",
            b"HELLO|Quang|500000|online",
            b"HELLO|Quang|" + b"9" * 5000 + b"|online",
            b"HELLO|Quang|abc|online",
            b"HELLO|Quang|5000|busy",
            b"HELLO|Quang|5000|ONLINE",
            b"HELLO||5000|online",
            b"HELLO| Quang|5000|online",
            "HELLO|Quang|５０００|online".encode("utf-8"),
            b"BYE|Quang",
            b"BYE|Quang|5000|extra",
            b"BYE||5000",
            b"PING|Quang|5000|online",
            b"\xff\xfe",
        ]
        for packet in bad_packets:
            with self.subTest(packet=packet):
                self.assertIsNone(protocol.parse_udp(packet))

    def test_parse_udp_accepts_bytes_like(self):
        self.assertEqual(
            protocol.parse_udp(bytearray(b"BYE|Quang|5000")),
            ["BYE", "Quang", "5000"],
        )
        self.assertIsNone(protocol.parse_udp("HELLO|Quang|5000|online"))

    def test_udp_helpers_validate_inputs(self):
        with self.assertRaises(ValueError):
            protocol.make_hello("", 5000, "online")
        with self.assertRaises(ValueError):
            protocol.make_hello(" Quang", 5000, "online")
        with self.assertRaises(ValueError):
            protocol.make_hello("Quang|Minh", 5000, "online")
        with self.assertRaises(ValueError):
            protocol.make_hello("Quang\nMinh", 5000, "online")
        with self.assertRaises(ValueError):
            protocol.make_hello("Quang", 0, "online")
        with self.assertRaises(ValueError):
            protocol.make_hello("Quang", 65536, "online")
        with self.assertRaises(TypeError):
            protocol.make_hello("Quang", "5000", "online")
        with self.assertRaises(ValueError):
            protocol.make_hello("Quang", 5000, "busy")
        with self.assertRaises(ValueError):
            protocol.make_bye("Quang|Minh", 5000)

    def test_name_validation_rejects_control_characters(self):
        bad_names = [
            "Quang\x1b[2J",
            "Quang\x00",
            "Quang\tMinh",
            "Quang\x7f",
            "Quang\x9b",
        ]
        for name in bad_names:
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    protocol.make_hello(name, 5000, "online")
                raw = f"HELLO|{name}|5000|online".encode("utf-8")
                self.assertIsNone(protocol.parse_udp(raw))

    def test_name_validation_enforces_utf8_byte_limit(self):
        too_long = "A" * (protocol.MAX_NAME_BYTES + 1)
        with self.assertRaises(ValueError):
            protocol.make_hello(too_long, 5000, "online")
        self.assertIsNone(
            protocol.parse_udp(
                f"HELLO|{too_long}|5000|online".encode("utf-8")
            )
        )

        max_name = "A" * protocol.MAX_NAME_BYTES
        parsed = protocol.parse_udp(
            protocol.make_hello(max_name, 5000, "online")
        )
        self.assertEqual(parsed[1], max_name)

        # The limit is bytes, not characters: 33 x 'é' is 66 UTF-8 bytes.
        multibyte = "é" * (protocol.MAX_NAME_BYTES // 2 + 1)
        with self.assertRaises(ValueError):
            protocol.make_hello(multibyte, 5000, "online")

    def test_is_valid_port_text_is_public(self):
        for good in ("1", "5000", "65535", "00001"):
            with self.subTest(good=good):
                self.assertTrue(protocol.is_valid_port_text(good))

        for bad in ("", "0", "65536", "123456", "abc", "１２３", None, 5000):
            with self.subTest(bad=bad):
                self.assertFalse(protocol.is_valid_port_text(bad))


if __name__ == "__main__":
    unittest.main(verbosity=2)
