# AGENTS.md — PROJECT-SOCKET (Part A: Core Networking)

## 1. Role & Scope Boundaries
You are implementing **Part A (Core Networking)** for a CLI Peer-to-Peer LAN Chat & File Sharing application in Python 3.
- **Files owned by Part A (You MAY create/edit):**
  - `protocol.py` — Application-layer wire protocol, framing, and safe socket stream readers.
  - `discovery.py` — UDP broadcast presence, peer list management, timeouts, and status updates.
  - `filetransfer.py` — Multi-threaded TCP file sending (with progress) and receiving (with cleanup on error).
  - Temporary test scripts prefixed with `test_` or `demo_part_a.py`.
- **Files owned by Part B (DO NOT create or modify):**
  - `ui.py`, `state.py`, `chat.py`, `lanchat.py`
- **Dependencies:** Use ONLY Python standard library (`socket`, `threading`, `os`, `time`, `typing`) for Part A modules.

---

## 2. Wire Protocol Specification (STRICT)

### 2.1 UDP Presence Broadcast (Default Port: `9999`)
- **Format (UTF-8 datagram):** `HELLO|<name>|<tcp_port>|<status>`
  - Example: `HELLO|Quan|5000|online`
  - `<status>` must be `"online"` or `"away"`.
- **Rules:**
  - Broadcast interval: every `3.0` seconds.
  - Peer timeout: remove peer if no packet received for `10.0` seconds.
  - Socket options (MUST be set BEFORE `bind()`): `SO_REUSEADDR = 1`, `SO_REUSEPORT = 1` (wrap in `try/except AttributeError, OSError`), and `SO_BROADCAST = 1`. Bind to `("", udp_port)`.
  - Support configurable broadcast IP (`bcast_ip`, default `"255.255.255.255"`, supports `"127.255.255.255"` for single-machine/Codespaces testing).
  - Ignore self-broadcasts by checking `(name == self.name and tcp_port == self.tcp_port)`.
  - Uniquely key peers by `name` (or `(name, tcp_port)`) rather than IP alone, so multiple instances on `127.0.0.1` coexist properly.
  - Silently ignore malformed/corrupted UDP datagrams without crashing.

### 2.2 TCP Stream Framing
TCP is a raw byte stream with no message boundaries. Never assume one `recv()` equals one message, and never `.decode()` raw file bytes.
- **Message frame:** `MSG|<length>|<utf-8 text>`
  - `<length>` is the byte length of `<utf-8 text>` (`len(text.encode("utf-8"))`).
- **File frame (sent over a dedicated TCP connection per transfer):** `FILE|<filename>|<size_in_bytes>|<raw file bytes>`
  - `<filename>` is base filename only (`os.path.basename(filepath)`).
  - `<size_in_bytes>` is exact integer byte size of the file.
- **Disconnect frame:** `BYE|`
- **Header Parsing Rule:** Read 1 byte at a time until `|` to extract tokens (`MSG`, `FILE`, `BYE` and their ASCII metadata fields), then switch to exact byte-length reading (`recv_exact` or chunked streaming) for the payload.

---

## 3. Public Interface Contract (For Integration with Part B)

All UI notifications from Part A MUST go through an injected callback `on_notify: Callable[[str], None] = print` so Part B can safely render messages above the user's input line without breaking terminal redraws.

### `protocol.py`
- `recv_exact(sock: socket.socket, num_bytes: int) -> bytes`: Loops on `sock.recv()` until exact `num_bytes` are read; raises `ConnectionError` if socket closes early.
- `recv_token(sock: socket.socket, delim: bytes = b"|", max_len: int = 1024) -> str`: Reads byte-by-byte until `delim`; raises `ConnectionError` on EOF or `ValueError` if `max_len` exceeded.
- `encode_hello(name: str, tcp_port: int, status: str) -> bytes`
- `parse_hello(data: bytes) -> tuple[str, int, str] | None`: Returns `(name, tcp_port, status)` or `None` if invalid.
- `send_msg(sock: socket.socket, text: str) -> None`
- `send_bye(sock: socket.socket) -> None`
- `recv_frame_header(sock: socket.socket) -> tuple[str, dict]`:
  - Returns `("BYE", {})`
  - Or `("MSG", {"length": int})` (caller then calls `recv_exact(sock, length).decode("utf-8")`)
  - Or `("FILE", {"filename": str, "size": int})` (caller then passes `sock` to `filetransfer.receive_file_stream(...)`)

### `discovery.py`
- `class PeerDiscovery`:
  - `__init__(self, name: str, tcp_port: int, udp_port: int = 9999, bcast_ip: str = "255.255.255.255", on_notify: Callable[[str], None] = print)`
  - `start() -> None` / `stop() -> None`: Starts/stops daemon broadcaster and listener threads.
  - `set_status(self, status: str) -> bool`: Validates `"online"` or `"away"`, updates state thread-safely, triggers immediate broadcast.
  - `get_status(self) -> str`
  - `get_online_users(self) -> list[dict]`: Thread-safe snapshot sorted by name. Each dict: `{"name": str, "ip": str, "tcp_port": int, "status": str, "last_seen": float}`.
  - `format_user_list(self) -> str`: Formats `/list` output (e.g., `  1. Minh   (192.168.1.12)  online`).
  - `resolve_peer(self, target: str) -> dict | None`: Resolves either 1-based index string (`"1"`) or peer name (`"Minh"`) from current online users.

### `filetransfer.py`
- `send_file_async(target_ip: str, target_port: int, filepath: str, on_progress: Callable[[str, int], None] | None = None, on_notify: Callable[[str], None] = print) -> threading.Thread | None`:
  - Checks `os.path.isfile(filepath)` BEFORE spawning thread; if missing, calls `on_notify` with an error and returns `None`.
  - Spawns a daemon thread that opens a TCP connection to `(target_ip, target_port)`, sends `FILE|<filename>|<size>|`, and streams file in `8192`-byte chunks.
  - Reports progress via `on_progress` / `on_notify` (e.g., every 10% and at 100%).
- `receive_file_stream(sock: socket.socket, filename: str, filesize: int, download_dir: str = "downloads", on_notify: Callable[[str], None] = print) -> bool`:
  - Ensures `download_dir` exists; sanitizes `filename` with `os.path.basename`.
  - Streams exact `filesize` bytes in `8192`-byte chunks directly to disk.
  - **Error handling:** If socket disconnects early or any exception occurs before `filesize` bytes are written, MUST delete the partial file in `finally`/`except` and notify via `on_notify`.