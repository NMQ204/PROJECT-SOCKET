# LAN Chat

Chat P2P trên mạng LAN, chạy trong console: UDP broadcast để các máy tự tìm
thấy nhau, TCP để chat và gửi file. Không cần server trung gian.

## Tính năng

- **Tìm nhau tự động:** mỗi máy broadcast `HELLO` qua UDP cổng 9999 mỗi 3 giây.
  Máy im lặng quá 15 giây bị coi là offline; khi thoát, máy gửi `BYE`.
- **Chat 1-1 qua TCP:** gõ tin trong lúc vẫn nhận tin, dòng đang gõ không bị vỡ
  (dùng `prompt_toolkit`).
- **Tin chưa đọc:** tin từ người khác (không phải người đang chat) được giữ lại,
  báo `New message from <tên> (n unread)`; mở `/chat` với người đó sẽ hiện lại.
- **Gửi file:** mỗi file đi trên một kết nối TCP riêng nên vẫn chat được trong
  lúc gửi; có báo tiến độ theo %. File nhận được lưu vào `downloads/`.
- **Xử lý lỗi:** mất kết nối giữa chừng thì xoá file `.part` dở dang; lệnh sai,
  file không tồn tại hay người không online đều chỉ báo lỗi, không làm chương
  trình dừng.
- **Trạng thái:** `online` hoặc `away`, hiện cho các máy khác qua `/list`.

## Cài đặt

Cần Python 3 và thư viện `prompt_toolkit`:

```bash
pip install -r requirements.txt
```

## Cách chạy

```bash
python -m lanchat --name <tên> --port <cổng TCP>
```

Trên Windows có thể dùng `py` thay cho `python`, ví dụ
`py -m lanchat --name Quang --port 5001`.

| Tham số | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `--name` | (bắt buộc) | Tên hiển thị, không chứa `\|`, tối đa 64 byte UTF-8 |
| `--port` | `5000` | Cổng TCP để nhận chat và file |
| `--bcast` | `255.255.255.255` | Địa chỉ broadcast cho UDP discovery |

Nếu cổng đang bị chương trình khác dùng, app báo `Port ... is in use` và thoát;
chọn `--port` khác.

### Thử trên 1 máy

Mở 2–3 cửa sổ terminal, mỗi cửa sổ một tên và một cổng khác nhau:

```bash
python -m lanchat --name Quang --port 5001
python -m lanchat --name Duy   --port 5002
```

Nếu máy không kết nối mạng, thêm `--bcast 127.255.255.255` vào mọi cửa sổ.

### Chạy trên 2 máy

1. Hai máy vào **cùng một mạng** Wi-Fi hoặc hotspot điện thoại. Wi-Fi trường
   thường chặn broadcast giữa các máy, nên dùng hotspot nếu `/list` không thấy
   nhau.
2. Trên Windows, đặt mạng là **Private**. Lần đầu chạy, Firewall hỏi thì chọn
   **Allow** cho Python (cả Private network).
3. Mỗi máy chạy một lệnh, cổng có thể giống nhau vì khác máy:

   ```bash
   python -m lanchat --name Quang --port 5001
   python -m lanchat --name Duy   --port 5001
   ```

4. Sau vài giây, `/list` trên mỗi máy sẽ thấy máy kia kèm IP thật.

## Lệnh

| Lệnh | Việc |
| --- | --- |
| `/list` | Danh sách người đang online (tên, IP:cổng, trạng thái) |
| `/chat <tên\|số>` | Mở chat với một người, theo tên hoặc số thứ tự trong `/list` |
| *(gõ chữ bất kỳ)* | Gửi tin nhắn cho người đang chat |
| `/send <đường dẫn file>` | Gửi file cho người đang chat |
| `/leave` | Đóng cuộc chat hiện tại |
| `/status online\|away` | Đổi trạng thái |
| `/help` | Xem danh sách lệnh |
| `/quit` | Thoát (gửi `BYE` cho các máy khác) |

## Giao thức

Bản đầy đủ nằm ở đầu `lanchat/protocol.py`; nếu tài liệu khác mâu thuẫn thì
file đó là nguồn chính.

```text
UDP, cổng 9999 (mỗi datagram là 1 thông điệp UTF-8):
    HELLO|<name>|<tcp_port>|<status>      gửi mỗi 3 giây
    BYE|<name>|<tcp_port>                 gửi 1 lần khi /quit

TCP (mỗi frame = 1 dòng header kết thúc bằng \n, sau đó đúng <len> byte):
    HI|<name>|<tcp_port>|<kind>\n         frame đầu tiên của mọi kết nối; kind = chat | file
    MSG|<len>\n<len byte UTF-8>           1 tin chat (len là số byte)
    FILE|<len>|<filename>\n<len byte>     chỉ trên kết nối kind = file
    BYE\n                                 đóng chat
```

TCP là dòng byte, không giữ ranh giới tin nhắn, nên bên nhận đọc header tới
`\n` rồi đọc đúng `<len>` byte (`recv_header` + `recv_exact`), không giả định
một lần `recv()` là một tin.

## Cấu trúc

```text
lanchat/
├── __main__.py       điểm vào: python -m lanchat
├── cli.py            tham số dòng lệnh và bảng lệnh
├── protocol.py       giao thức, đóng/mở frame TCP, thông điệp UDP
├── discovery.py      UDP broadcast, bảng peer, timeout, trạng thái
├── filetransfer.py   gửi/nhận file trên kết nối riêng, tiến độ, dọn file .part
├── chat.py           TCP acceptor, nhận tin, /chat, tin chưa đọc, /leave
├── state.py          dữ liệu dùng chung + lock
└── ui.py             in an toàn từ nhiều thread (prompt_toolkit)

tests/
├── test_protocol.py
├── test_discovery.py
└── test_filetransfer.py

docs/
├── assignment/       đề bài và kế hoạch
└── reference/        code tham khảo của thầy
```

## Chạy test

```bash
pip install -r requirements.txt
python -m unittest discover -v
```

62 test, gồm cả integration test dùng process và socket thật: framing TCP,
discovery qua UDP, gửi file, chặn tên file chứa đường dẫn, mất kết nối giữa
chừng và báo tiến độ.

## Phân công

| Phần | File | Người |
| --- | --- | --- |
| A, core networking | `protocol.py`, `discovery.py`, `filetransfer.py` và test | Thành viên A |
| B, application layer | `chat.py`, `ui.py`, `state.py`, `cli.py` | Thành viên B |

## Quy tắc khi sửa code

- In ra màn hình từ thread mạng: chỉ dùng `ui.show / ui.info / ui.error /
  ui.progress`, không `print`.
- Đọc/ghi `state.peers`, `state.chats`, `state.current_partner` luôn trong
  `with state.lock:`; gọi `ui` bên ngoài lock.
- Gửi header/tin nhắn TCP bằng `protocol.send_frame`; khi gửi file thì gửi
  header bằng `send_frame` rồi stream từng chunk 64 KB bằng `sendall`.
- Nhận TCP bằng `recv_header` + `recv_exact`; không giả định một `recv()` là
  một message.
