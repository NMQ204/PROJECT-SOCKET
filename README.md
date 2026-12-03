# LAN Chat

Chat P2P trên LAN: UDP broadcast để tìm nhau, TCP để chat và gửi file.

## Trạng thái

- **Part A (core networking)** — hoàn thành: `protocol.py`, `discovery.py`,
  `filetransfer.py` và test đi kèm.
- **Part B (application layer)** — đang hoàn thiện: `ui.py`, `state.py`,
  `chat.py`, `lanchat.py`.
- Giao thức chuẩn được ghi ở đầu `protocol.py`. Nếu tài liệu khác mâu thuẫn,
  `protocol.py` là nguồn chính.

## Cài và chạy

```bash
pip install -r requirements.txt
python lanchat.py --name Quang --port 5001
```

Thử nhiều instance trên 1 máy: mở thêm cửa sổ, đổi `--name` và `--port`.
Không có mạng: thêm `--bcast 127.255.255.255`.
Trên Windows, lần đầu chạy Firewall sẽ hỏi thì chọn **Allow** (cả Private network).

## Chạy test

```bash
python3 -m unittest discover -v
```

Test sẽ chạy toàn bộ `test_protocol.py`, `test_discovery.py`,
`test_filetransfer.py`, gồm cả integration test dùng process/socket thật.

## Ai làm file nào

| File | Người | Việc | Trạng thái |
| --- | --- | --- | --- |
| `protocol.py` | A | `send_frame`, `recv_header`, `recv_exact`, UDP helpers | Xong |
| `discovery.py` | A | UDP broadcaster/listener, timeout 10 s, `/list`, `/status` | Xong |
| `filetransfer.py` | A | Gửi/nhận file, tiến độ %, xoá file dở khi lỗi | Xong |
| `chat.py` | B | TCP acceptor, receiver, `/chat`, gửi tin, tin chưa đọc, `/leave` | Đang làm |
| `ui.py` | B | In an toàn từ nhiều thread (prompt_toolkit) | Đã chạy được |
| `state.py` | B | Dữ liệu dùng chung + `lock` | Xong |
| `lanchat.py` | chung | Tham số + bảng lệnh | Đã có khung |

Phần B còn `TODO(B)` trong `chat.py` và phần làm đẹp tiến độ trong `ui.py`.

## Quy tắc

- In ra màn hình từ thread mạng: chỉ dùng `ui.show / ui.info / ui.error /
  ui.progress`, không `print`.
- Đọc/ghi `state.peers`, `state.chats`, `state.current_partner` luôn trong
  `with state.lock:`; gọi `ui` bên ngoài lock.
- Gửi header/tin nhắn TCP bằng `protocol.send_frame`; khi gửi file thì gửi
  header bằng `send_frame` rồi stream từng chunk 64 KB bằng `sendall`.
- Nhận TCP bằng `recv_header` + `recv_exact`; không giả định một `recv()` là
  một message.
