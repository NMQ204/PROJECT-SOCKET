# LAN Chat (khung)

Chat P2P trên LAN: UDP broadcast để tìm nhau, TCP để chat và gửi file.

## Cài và chạy (Windows)

```
pip install -r requirements.txt
python lanchat.py --name Quang --port 5001
```

Thử nhiều instance trên 1 máy: mở thêm cửa sổ, đổi `--name` và `--port`.
Không có mạng: thêm `--bcast 127.255.255.255`.
Lần đầu chạy, Windows hỏi Firewall thì chọn **Allow** (cả Private network).

## Ai làm file nào

| File | Người | Việc |
| --- | --- | --- |
| `protocol.py` | A | `send_frame`, `recv_header`, `recv_exact` (giao thức ghi ở đầu file) |
| `discovery.py` | A | UDP broadcaster/listener, timeout 10 s, `/list`, `/status` |
| `filetransfer.py` | A | Gửi/nhận file, %, xoá file dở khi lỗi |
| `chat.py` | B | TCP acceptor, receiver, `/chat`, gửi tin, tin chưa đọc, `/leave` |
| `ui.py` | B | In an toàn từ nhiều thread (đã chạy được bằng prompt_toolkit) |
| `state.py` | B | Dữ liệu dùng chung + `lock` |
| `lanchat.py` | chung | Tham số + bảng lệnh |

Tìm `TODO(A)` / `TODO(B)` để biết chỗ cần viết. Không đổi tên hay tham số các hàm
đã có mà chưa báo người kia, vì code của người kia đang gọi chúng.

## Quy tắc

- In ra màn hình từ thread mạng: chỉ dùng `ui.show / ui.info / ui.error`, không `print`.
- Đọc/ghi `state.peers`, `state.chats`, `state.current_partner` luôn trong `with state.lock:`.
- Gửi TCP luôn bằng `protocol.send_frame` (dùng `sendall`), nhận bằng `recv_header` + `recv_exact`.
