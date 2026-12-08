# AGENTS.md — PROJECT-SOCKET

Peer-to-peer LAN chat and file-sharing CLI written in Python 3.

## 1. Repository layout and ownership

**Part A — core networking**
- `lanchat/protocol.py` — wire protocol, TCP framing, safe stream readers.
- `lanchat/discovery.py` — UDP presence broadcast, peer table, timeouts, status.
- `lanchat/filetransfer.py` — dedicated-connection file send/receive with progress
  and cleanup.
- Tests: `tests/test_protocol.py`, `tests/test_discovery.py`,
  `tests/test_filetransfer.py`.

**Part B — application layer**
- `lanchat/ui.py`, `lanchat/state.py`, `lanchat/chat.py`, `lanchat/cli.py`.

Do not modify Part B files without coordinating with their owner. Part A modules
must use only the Python standard library.

The entry point is `lanchat/__main__.py`; run the app with `python -m lanchat`.

## 2. Rules for network code

- All output from network threads goes through `ui.show()`, `ui.info()`,
  `ui.error()`, or `ui.progress()`. Never call `print()` from a network thread.
- Read and write `state.peers`, `state.chats`, and `state.current_partner`
  inside `with state.lock:`.
- Call `ui` notifications **outside** `state.lock` to avoid holding the lock
  while another thread prints.
- The canonical wire format is documented at the top of
  `lanchat/protocol.py`. If this file and that module disagree, the module wins.

## 3. Wire protocol

### 3.1 UDP presence (port 9999)

Datagrams are UTF-8, with no trailing newline:

```text
HELLO|<name>|<tcp_port>|<status>
BYE|<name>|<tcp_port>
```

- `status` is `online` or `away`.
- `HELLO` is broadcast every `3.0` seconds.
- A peer is removed after `10.0` seconds without a `HELLO`.
- `BYE` is sent once when a node exits.
- Set `SO_REUSEADDR`, `SO_REUSEPORT` (best effort), and `SO_BROADCAST` before
  `bind(("", 9999))`.
- The broadcast address is configurable; use `127.255.255.255` for
  single-machine/Codespaces testing.
- Ignore your own broadcast by the exact `(name, tcp_port)` pair.
- Key peers by name, and take the peer IP from `recvfrom()` rather than from
  the datagram body.
- Silently ignore malformed datagrams.

### 3.2 TCP framing

Every frame is a header line ending in `\n`, followed by exactly `<len>` payload
bytes. The receiver tolerates `\r\n`, but the sender uses `\n`.

```text
HI|<name>|<tcp_port>|<kind>\n       first frame on EVERY connection; kind = chat | file
MSG|<len>\n<len bytes UTF-8>        one chat message
FILE|<len>|<filename>\n<len bytes>  file data, only on a connection with kind=file
BYE\n                               close the chat connection
```

- `<len>` is a byte count, not a character count.
- File names are base names only and must not contain `|`, `\n`, or `\r`.
- `recv_header()` returns a list of header fields, `[]` on a clean EOF at a
  frame boundary, raises `ConnectionError` if the peer closes mid-header, and
  raises `ValueError` for empty, invalid-UTF-8, or oversized headers.
- Never assume one `recv()` equals one message, and never decode raw file bytes.

### 3.3 File transfer

- Every transfer uses its own TCP connection and daemon thread, so a large file
  never blocks chat.
- Sender: connect, send `HI|...|file`, send `FILE|<size>|<filename>`, then
  stream the file in 64 KB chunks with `sendall()`.
- Receiver: read the `FILE` header, write to `downloads/<basename>.part`, and
  call `os.replace()` only after receiving exactly `<size>` bytes.
- On any error or early disconnect, delete the `.part` file and report the error.
- Report progress at 10% milestones (and once at 100%).

## 4. Public API

### `lanchat/protocol.py`
- `send_frame(sock, header: str, payload: bytes = b"") -> None`
- `recv_header(sock, max_len: int = MAX_HEADER) -> list[str]`
- `recv_exact(sock, n: int) -> bytes`
- `make_hello(name, tcp_port, status) -> bytes`
- `make_bye(name, tcp_port) -> bytes`
- `parse_udp(data) -> list[str] | None`
- Constants: `UDP_PORT`, `BROADCAST_INTERVAL`, `PEER_TIMEOUT`, `MAX_HEADER`,
  `RECV_CHUNK`, `VALID_STATUSES`.

### `lanchat/discovery.py`
- `start(bcast_addr: str = "255.255.255.255") -> None`
- `stop() -> None`
- `set_status(status: str) -> bool`
- `get_status() -> str`
- `get_peers() -> list[state.Peer]` — sorted copies, safe to keep.
- `find_peer(name_or_number: str) -> state.Peer | None` — accepts a name or a
  1-based index from `/list`.

### `lanchat/filetransfer.py`
- `send_file(peer, path: str) -> None` — validates the file, then starts a
  daemon sender thread and returns immediately.
- `receive_file(sock, from_name: str) -> None` — reads the `FILE` header, saves
  the file, closes the socket, and cleans up on failure.
- Constants: `CHUNK` (64 KB), `DOWNLOAD_DIR` (`"downloads"`).

## 5. Integration with Part B

- `lanchat/cli.py` calls `discovery.get_peers()`, `discovery.find_peer()`,
  `discovery.start(bcast)`, `discovery.set_status()`, `discovery.stop()`,
  `chat.*`, and `filetransfer.send_file()`.
- `lanchat/chat.py` owns the TCP acceptor and `_handle_conn()`. It must read the
  first `HI` frame and route by `kind`:
  - `kind == "file"` → call `filetransfer.receive_file(sock, name)` and return.
  - `kind == "chat"` → register the connection and run `_chat_receiver()`.
- `lanchat/chat.py` must **not** read the `FILE` header itself;
  `receive_file()` does.
- Do not close the socket before calling `receive_file()`; it owns and closes it.
- Do not set a short socket timeout on file connections. A long transfer may
  legitimately take much longer than a chat timeout.
- Chat messages use `protocol.send_frame(sock, f"MSG|{len(data)}", data)` and
  `recv_header()` + `recv_exact()`. A message is at most `chat.MAX_MSG_BYTES`
  (64 KB); larger `MSG` frames are rejected and the connection is closed.

## 6. Tests

Run the full suite from the repository root:

```bash
python3 -m unittest discover -v
```

The test suite covers framing, UDP discovery with real child processes, file
transfer over sockets, path-traversal rejection, interrupted transfers, and
progress reporting.
