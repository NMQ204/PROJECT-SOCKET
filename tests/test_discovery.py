"""
test_discovery.py - test cho discovery.py (NGUOI A)

Chay:
    python -m unittest -v tests.test_discovery
    # hoac toan bo
    python -m unittest discover -v

Gom 2 phan:
  1. Unit test: cap nhat peer, timeout, BYE, get_peers/find_peer/set_status.
  2. Integration test: 3 process that, bind cung 1 cong UDP tren loopback,
     kiem tra tu tim thay nhau, BYE va timeout.

Integration dung timing ngan (BROADCAST_INTERVAL/PEER_TIMEOUT duoc patch
trong process con) de test nhanh; logic timeout mac dinh 15 giay duoc test
rieng o phan unit.
"""
import json
import os
import socket
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

from lanchat import discovery
from lanchat import protocol
from lanchat import state

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FakeUI:
    def __init__(self):
        self.infos = []
        self.errors = []
        self.shows = []

    def info(self, text):
        self.infos.append(text)

    def error(self, text):
        self.errors.append(text)

    def show(self, text):
        self.shows.append(text)

    def progress(self, label, percent):
        pass


class DiscoveryUnitTests(unittest.TestCase):

    def setUp(self):
        self.fake_ui = FakeUI()
        self._old_ui = discovery.ui
        discovery.ui = self.fake_ui

        with state.lock:
            self._old_peers = dict(state.peers)
            self._old_name = state.my_name
            self._old_port = state.my_tcp_port
            self._old_status = state.my_status

            state.peers.clear()
            state.my_name = "Me"
            state.my_tcp_port = 5000
            state.my_status = "online"
            discovery._known_peers.clear()

        discovery._wake_event.clear()

    def tearDown(self):
        discovery.stop()
        discovery.ui = self._old_ui
        discovery._wake_event.clear()

        with state.lock:
            state.peers.clear()
            state.peers.update(self._old_peers)
            state.my_name = self._old_name
            state.my_tcp_port = self._old_port
            state.my_status = self._old_status
            discovery._known_peers.clear()

    def _add_peer(self, name, tcp_port=5001, status="online", last_seen=0.0,
                  ip="127.0.0.1"):
        with state.lock:
            state.peers[name] = state.Peer(
                name=name,
                ip=ip,
                tcp_port=tcp_port,
                status=status,
                last_seen=last_seen,
            )

    def test_upsert_peer_new_then_update(self):
        peer, created = discovery._upsert_peer(
            "Minh", "10.0.0.5", 5001, "online", now=100.0
        )
        self.assertTrue(created)
        self.assertEqual(peer.name, "Minh")
        self.assertEqual(peer.ip, "10.0.0.5")
        self.assertEqual(peer.last_seen, 100.0)
        self.assertIsNot(peer, state.peers["Minh"])

        old_copy = peer
        peer2, created2 = discovery._upsert_peer(
            "Minh", "10.0.0.6", 5002, "away", now=105.0
        )
        self.assertFalse(created2)
        self.assertEqual(peer2.ip, "10.0.0.6")
        self.assertEqual(peer2.tcp_port, 5002)
        self.assertEqual(peer2.status, "away")
        self.assertEqual(peer2.last_seen, 105.0)

        # Ban sao cu khong bi thay doi theo object trong state.
        self.assertEqual(old_copy.ip, "10.0.0.5")
        stored = state.peers["Minh"]
        self.assertEqual(stored.ip, "10.0.0.6")
        self.assertEqual(stored.tcp_port, 5002)
        self.assertEqual(stored.status, "away")

    def test_remove_peer_requires_matching_name_and_port(self):
        self._add_peer("Minh", tcp_port=5001)

        self.assertIsNone(discovery._remove_peer("Minh", 5002))
        self.assertIn("Minh", state.peers)

        removed = discovery._remove_peer("Minh", 5001)
        self.assertIsNotNone(removed)
        self.assertEqual(removed.name, "Minh")
        self.assertNotIn("Minh", state.peers)
        self.assertIsNone(discovery._remove_peer("Minh", 5001))

    def test_expire_peers_default_timeout_boundary(self):
        self._add_peer("Old", last_seen=100.0)
        self._add_peer("Fresh", tcp_port=5002, last_seen=105.0)

        expired = discovery._expire_peers(now=114.999)
        self.assertEqual(expired, [])
        self.assertIn("Old", state.peers)

        # Dung 15 giay cung bi xoa (>= PEER_TIMEOUT).
        expired = discovery._expire_peers(now=115.0)
        self.assertEqual([p.name for p in expired], ["Old"])
        self.assertNotIn("Old", state.peers)
        self.assertIn("Fresh", state.peers)

    def test_notify_expired_calls_offline_outside_lock(self):
        self._add_peer("Old", last_seen=time.time() - protocol.PEER_TIMEOUT - 1)
        discovery._notify_expired()
        self.assertNotIn("Old", state.peers)
        self.assertTrue(
            any("Old went offline" in line for line in self.fake_ui.infos)
        )

    def test_handle_datagram_self_ignore_and_online_offline(self):
        # Goi cua chinh minh: dung ca ten + tcp_port -> bo qua.
        discovery._handle_datagram(
            protocol.make_hello("Me", 5000, "online"),
            ("127.0.0.1", 9999),
        )
        self.assertEqual(state.peers, {})
        self.assertEqual(self.fake_ui.infos, [])

        # Cung ten nhung khac port la instance khac -> khong bo qua.
        discovery._handle_datagram(
            protocol.make_hello("Me", 5001, "online"),
            ("127.0.0.1", 9999),
        )
        self.assertIn("Me", state.peers)
        self.assertEqual(state.peers["Me"].tcp_port, 5001)

        # HELLO tu peer khac: them peer, lay IP tu addr, bao online 1 lan.
        discovery._handle_datagram(
            protocol.make_hello("Minh", 5002, "online"),
            ("10.0.0.5", 6000),
        )
        self.assertEqual(state.peers["Minh"].ip, "10.0.0.5")
        self.assertEqual(state.peers["Minh"].tcp_port, 5002)
        self.assertTrue(
            any("Minh is online (10.0.0.5)" in line for line in self.fake_ui.infos)
        )
        online_count = sum("Minh is online" in line for line in self.fake_ui.infos)
        self.assertEqual(online_count, 1)

        # HELLO lap lai: chi cap nhat status/last_seen, khong bao online lai.
        discovery._handle_datagram(
            protocol.make_hello("Minh", 5002, "away"),
            ("10.0.0.5", 6000),
        )
        self.assertEqual(state.peers["Minh"].status, "away")
        online_count = sum("Minh is online" in line for line in self.fake_ui.infos)
        self.assertEqual(online_count, 1)

        # BYE sai port -> khong xoa.
        discovery._handle_datagram(
            protocol.make_bye("Minh", 9999),
            ("10.0.0.5", 6000),
        )
        self.assertIn("Minh", state.peers)
        self.assertFalse(
            any("Minh went offline" in line for line in self.fake_ui.infos)
        )

        # BYE dung port -> xoa va bao offline.
        discovery._handle_datagram(
            protocol.make_bye("Minh", 5002),
            ("10.0.0.5", 6000),
        )
        self.assertNotIn("Minh", state.peers)
        self.assertTrue(
            any("Minh went offline" in line for line in self.fake_ui.infos)
        )

    def test_handle_datagram_ignores_garbage(self):
        bad_packets = [
            b"",
            b"garbage",
            b"HELLO|X|not-a-port|online",
            b"HELLO|X|999999|online",
            b"HELLO|X|5001|busy",
            b"HELLO|X|5001|online|extra",
            b"BYE|X",
            b"\xff\xfe",
        ]
        for packet in bad_packets:
            with self.subTest(packet=packet):
                discovery._handle_datagram(packet, ("127.0.0.1", 9999))
        self.assertEqual(state.peers, {})

    def test_get_peers_sorted_snapshot(self):
        self._add_peer("Minh", tcp_port=5001)
        self._add_peer("an", tcp_port=5002)
        self._add_peer("Lan", tcp_port=5003)

        peers = discovery.get_peers()
        self.assertEqual([p.name for p in peers], ["an", "Lan", "Minh"])
        self.assertIsNot(peers[0], state.peers["an"])

        peers[0].status = "away"
        self.assertEqual(state.peers["an"].status, "online")

    def test_find_peer_by_index_and_name(self):
        self._add_peer("Minh", tcp_port=5001)
        self._add_peer("an", tcp_port=5002)
        self._add_peer("Lan", tcp_port=5003)

        # Sap xep: an = 1, Lan = 2, Minh = 3.
        self.assertEqual(discovery.find_peer("1").name, "an")
        self.assertEqual(discovery.find_peer(" 2 ").name, "Lan")
        self.assertEqual(discovery.find_peer("minh").name, "Minh")
        self.assertEqual(discovery.find_peer("MINH").name, "Minh")
        self.assertEqual(discovery.find_peer("Lan").tcp_port, 5003)

        for value in ("0", "4", "", "   ", None, 2):
            with self.subTest(value=value):
                self.assertIsNone(discovery.find_peer(value))

    def test_find_peer_exact_name_beats_numeric_index(self):
        self._add_peer("2", tcp_port=5010)
        self._add_peer("an", tcp_port=5001)

        # Sorted list: ["2", "an"]. Old numeric-first lookup would return "an"
        # for query "2", making the peer named "2" unreachable.
        self.assertEqual(discovery.find_peer("2").name, "2")

    def test_find_known_peer_survives_timeout_and_is_removed_by_bye(self):
        discovery._handle_datagram(
            protocol.make_hello("Minh", 5001, "online"),
            ("10.0.0.5", 6000),
        )
        self.assertEqual(discovery.find_known_peer("minh").tcp_port, 5001)

        discovery._expire_peers(now=time.time() + protocol.PEER_TIMEOUT + 1)
        self.assertNotIn("Minh", state.peers)

        known = discovery.find_known_peer("MINH")
        self.assertIsNotNone(known)
        self.assertEqual((known.ip, known.tcp_port), ("10.0.0.5", 5001))

        discovery._handle_datagram(
            protocol.make_bye("Minh", 5001),
            ("10.0.0.5", 6000),
        )
        self.assertIsNone(discovery.find_known_peer("Minh"))

    def test_listener_retries_after_transient_oserror(self):
        class FlakySocket:
            def __init__(self):
                self.calls = 0

            def recvfrom(self, _size):
                self.calls += 1
                if self.calls == 1:
                    raise OSError("temporary UDP failure")
                if self.calls == 2:
                    return b"HELLO|Minh|5001|online", ("127.0.0.1", 6000)
                raise socket.timeout()

        fake_sock = FlakySocket()
        stop_event = threading.Event()
        handled = threading.Event()

        def handle(_data, _addr):
            handled.set()

        with mock.patch.object(discovery, "_handle_datagram", side_effect=handle), \
                mock.patch.object(discovery, "_notify_expired"):
            thread = threading.Thread(
                target=discovery._listener,
                args=(fake_sock, stop_event),
                daemon=True,
            )
            thread.start()
            self.assertTrue(handled.wait(2.0), "listener died after OSError")
            stop_event.set()
            thread.join(2.0)

        self.assertFalse(thread.is_alive())
        self.assertGreaterEqual(fake_sock.calls, 2)
        self.assertTrue(
            any("will retry" in line for line in self.fake_ui.errors),
            self.fake_ui.errors,
        )

    def test_set_status_validates_and_wakes_broadcaster(self):
        discovery._wake_event.clear()

        self.assertFalse(discovery.set_status("busy"))
        self.assertEqual(discovery.get_status(), "online")
        self.assertFalse(discovery._wake_event.is_set())

        self.assertTrue(discovery.set_status("away"))
        self.assertEqual(discovery.get_status(), "away")
        self.assertTrue(discovery._wake_event.is_set())

        self.assertTrue(discovery.set_status("online"))
        self.assertEqual(state.my_status, "online")

    def test_start_rejects_invalid_identity(self):
        state.my_name = "bad|name"
        discovery.start()
        self.assertFalse(discovery._started)
        self.assertTrue(
            any("Cannot start discovery" in line for line in self.fake_ui.errors)
        )

    def test_start_handles_socket_open_error(self):
        with mock.patch.object(
            discovery, "_open_socket", side_effect=OSError("address in use")
        ):
            discovery.start()
        self.assertFalse(discovery._started)
        self.assertTrue(
            any("Cannot open UDP port" in line for line in self.fake_ui.errors)
        )

    def test_stop_without_start_is_noop(self):
        discovery.stop()
        discovery.stop()
        self.assertFalse(discovery._started)


# --- Integration test: 3 process that -------------------------------------

NODE_CODE = r"""
import json
import sys
import time

from lanchat import discovery
from lanchat import protocol
from lanchat import state


class QuietUI:
    def info(self, msg):
        print("LOG " + msg, file=sys.stderr, flush=True)

    def error(self, msg):
        print("ERR " + msg, file=sys.stderr, flush=True)

    def show(self, msg):
        print("SHOW " + msg, file=sys.stderr, flush=True)

    def progress(self, label, percent):
        pass


name = sys.argv[1]
tcp_port = int(sys.argv[2])
udp_port = int(sys.argv[3])
bcast_addr = sys.argv[4]
duration = float(sys.argv[5])
status = sys.argv[6]
stop_after = float(sys.argv[7])
interval = float(sys.argv[8])
timeout = float(sys.argv[9])

state.my_name = name
state.my_tcp_port = tcp_port
state.my_status = status

protocol.UDP_PORT = udp_port
protocol.BROADCAST_INTERVAL = interval
protocol.PEER_TIMEOUT = timeout

discovery.ui = QuietUI()
discovery.start(bcast_addr)

started = time.monotonic()
stopped = False
while True:
    elapsed = time.monotonic() - started
    if stop_after > 0 and elapsed >= stop_after:
        discovery.stop()
        stopped = True
        break
    if elapsed >= duration:
        break
    time.sleep(0.05)

peers = [
    {
        "name": p.name,
        "ip": p.ip,
        "tcp_port": p.tcp_port,
        "status": p.status,
    }
    for p in discovery.get_peers()
]
print(
    "RESULT " + json.dumps({"name": name, "stopped": stopped, "peers": peers}),
    flush=True,
)
# Khong goi stop() o day: process exit tu dong dong socket. Tranh viec mot
# node gui BYE truoc khi cac node khac kip chup snapshot cuoi.
"""


def _free_udp_port():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]
    finally:
        sock.close()


def _result_from_stdout(testcase, stdout):
    lines = [
        line[len("RESULT "):]
        for line in stdout.splitlines()
        if line.startswith("RESULT ")
    ]
    testcase.assertEqual(len(lines), 1, f"stdout:\n{stdout}")
    return json.loads(lines[0])


class DiscoveryIntegrationTests(unittest.TestCase):

    def _spawn(self, name, tcp_port, udp_port, duration, status="online",
               stop_after=0.0, interval=0.2, timeout=2.0):
        args = [
            sys.executable,
            "-u",
            "-c",
            NODE_CODE,
            name,
            str(tcp_port),
            str(udp_port),
            "127.255.255.255",
            str(duration),
            status,
            str(stop_after),
            str(interval),
            str(timeout),
        ]
        return subprocess.Popen(
            args,
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

    def _communicate_all(self, procs, timeout=15):
        results = []
        try:
            for proc in procs:
                stdout, stderr = proc.communicate(timeout=timeout)
                results.append((proc.returncode, stdout, stderr))
            return results
        finally:
            for proc in procs:
                if proc.poll() is None:
                    proc.kill()
            for proc in procs:
                if proc.poll() is None:
                    proc.communicate()

    def _send_junk(self, udp_port):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            bad_packets = [
                b"",
                b"garbage",
                b"HELLO|X|not-a-port|online",
                b"HELLO|X|999999|online",
                b"HELLO|X|5001|online|extra",
                b"\xff\xfe",
            ]
            for _ in range(3):
                for packet in bad_packets:
                    sock.sendto(packet, ("127.0.0.1", udp_port))
                    time.sleep(0.01)
        finally:
            sock.close()

    def test_three_instances_discover_each_other_and_ignore_self(self):
        udp_port = _free_udp_port()
        specs = [
            ("A", 5001, "away"),
            ("B", 5002, "online"),
            ("C", 5003, "online"),
        ]
        procs = [
            self._spawn(name, tcp_port, udp_port, duration=2.0, status=status)
            for name, tcp_port, status in specs
        ]

        time.sleep(0.4)
        self._send_junk(udp_port)

        outputs = self._communicate_all(procs)
        for proc, (returncode, stdout, stderr) in zip(procs, outputs):
            self.assertEqual(returncode, 0, f"stderr:\n{stderr}")

        results = {}
        for _, stdout, _ in outputs:
            result = _result_from_stdout(self, stdout)
            results[result["name"]] = result
        self.assertEqual(set(results), {"A", "B", "C"})

        expected_ports = {"A": 5001, "B": 5002, "C": 5003}

        for name, result in results.items():
            peers = {peer["name"]: peer for peer in result["peers"]}
            self.assertEqual(set(peers), set(expected_ports) - {name})
            self.assertNotIn(name, peers)

            for peer_name, peer in peers.items():
                self.assertEqual(peer["tcp_port"], expected_ports[peer_name])
                self.assertTrue(peer["ip"].startswith("127."), peer)
                if peer_name == "A":
                    self.assertEqual(peer["status"], "away")
                else:
                    self.assertEqual(peer["status"], "online")

    def test_bye_removes_peer_immediately(self):
        udp_port = _free_udp_port()

        observer = self._spawn(
            "B", 5002, udp_port, duration=2.5, interval=0.2, timeout=1.0
        )
        time.sleep(0.4)

        leaver = self._spawn(
            "A", 5001, udp_port, duration=5.0, stop_after=0.8,
            interval=0.2, timeout=1.0,
        )

        outputs = self._communicate_all([leaver, observer])
        for proc, (returncode, stdout, stderr) in zip([leaver, observer], outputs):
            self.assertEqual(returncode, 0, f"stderr:\n{stderr}")

        leaver_result = _result_from_stdout(self, outputs[0][1])
        observer_result = _result_from_stdout(self, outputs[1][1])
        observer_stderr = outputs[1][2]

        self.assertTrue(leaver_result["stopped"])
        self.assertEqual(observer_result["peers"], [])
        self.assertIn("A is online", observer_stderr)
        self.assertIn("A went offline", observer_stderr)

    def test_killed_peer_times_out(self):
        udp_port = _free_udp_port()

        observer = self._spawn(
            "B", 5002, udp_port, duration=3.0, interval=0.2, timeout=1.0
        )
        time.sleep(0.4)
        victim = self._spawn(
            "A", 5001, udp_port, duration=5.0, interval=0.2, timeout=1.0
        )
        time.sleep(0.8)

        try:
            victim.kill()
            victim.communicate(timeout=5)
            observer_stdout, observer_stderr = observer.communicate(timeout=10)
        finally:
            for proc in (victim, observer):
                if proc.poll() is None:
                    proc.kill()
            for proc in (victim, observer):
                if proc.poll() is None:
                    proc.communicate()

        self.assertEqual(observer.returncode, 0, f"stderr:\n{observer_stderr}")
        observer_result = _result_from_stdout(self, observer_stdout)
        self.assertEqual(observer_result["peers"], [])
        self.assertIn("A is online", observer_stderr)
        self.assertIn("A went offline", observer_stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
