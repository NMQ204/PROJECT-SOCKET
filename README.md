# LAN Chat

Chat P2P trên LAN: UDP broadcast để tìm nhau, TCP để chat và gửi file.

## Trạng thái

- **Part A (core networking)** — hoàn thành: `lanchat/protocol.py`,
  `lanchat/discovery.py`, `lanchat/filetransfer.py` và test đi kèm.
- **Part B (application layer)** — đang hoàn thiện: `lanchat/ui.py`,
  `lanchat/state.py`, `lanchat/chat.py`, `lanchat/cli.py`.
- Giao thức chuẩn được ghi ở đầu `lanchat/protocol.py`. Nếu tài liệu khác
  mâu thuẫn, file đó là nguồn chính.

## Cấu trúc

```text
lanchat/        code chạy chính (Part A + Part B)
tests/          unit test và integration test
docs/           đề bài, kế hoạch, code tham khảo của thầy
```

Chi tiết:

```text
lanchat/
├── __main__.py
├── cli.py
├── protocol.py
├── discovery.py
├── filetransfer.py
├── chat.py
├── state.py
└── ui.py

tests/
├── test_protocol.py
├── test_discovery.py
└── test_filetransfer.py

docs/
├── assignment/
│   ├── Kế hoạch project LAN Chat (2 người).docx
│   └── LAN_Chat_Socket_Project.docx
└── reference/
    ├── chat_redraw.cpp
    ├── option_a_prompt_toolkit.py
    ├── option_b_manual_redraw.py
    └── udp_broadcast_demo.py
```

## Cài và chạy

```bash
pip install -r requirements.txt
python -m lanchat --name Quang --port 5001
```

Thử nhiều instance trên 1 máy: mở thêm cửa sổ, đổi `--name` và `--port`.
Không có mạng: thêm `--bcast 127.255.255.255`.
Trên Windows, lần đầu chạy Firewall sẽ hỏi thì chọn **Allow** (cả Private network).

## Chạy test

```bash
python3 -m unittest discover -v
```

Test sẽ chạy toàn bộ `tests/test_protocol.py`, `tests/test_discovery.py`,
`tests/test_filetransfer.py`, gồm cả integration test dùng process/socket thật.

## Ai làm file nào

| File | Người | Việc | Trạng thái |
| --- | --- | --- | --- |
| `lanchat/protocol.py` | A | `send_frame`, `recv_header`, `recv_exact`, UDP helpers | Xong |
| `lanchat/discovery.py` | A | UDP broadcaster/listener, timeout 10 s, `/list`, `/status` | Xong |
| `lanchat/filetransfer.py` | A | Gửi/nhận file, tiến độ %, xoá file dở khi lỗi | Xong |
| `lanchat/chat.py` | B | TCP acceptor, receiver, `/chat`, gửi tin, tin chưa đọc, `/leave` | Đang làm |
| `lanchat/ui.py` | B | In an toàn từ nhiều thread (prompt_toolkit) | Đã chạy được |
| `lanchat/state.py` | B | Dữ liệu dùng chung + `lock` | Xong |
| `lanchat/cli.py` | chung | Tham số + bảng lệnh | Đã có khung |

Phần B còn `TODO(B)` trong `lanchat/chat.py` và phần làm đẹp tiến độ trong
`lanchat/ui.py`.

## Quy tắc

- In ra màn hình từ thread mạng: chỉ dùng `ui.show / ui.info / ui.error /
  ui.progress`, không `print`.
- Đọc/ghi `state.peers`, `state.chats`, `state.current_partner` luôn trong
  `with state.lock:`; gọi `ui` bên ngoài lock.
- Gửi header/tin nhắn TCP bằng `protocol.send_frame`; khi gửi file thì gửi
  header bằng `send_frame` rồi stream từng chunk 64 KB bằng `sendall`.
- Nhận TCP bằng `recv_header` + `recv_exact`; không giả định một `recv()` là
  một message.
