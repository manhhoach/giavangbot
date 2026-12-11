# Telegram Bot Theo Dõi & Cảnh Báo Giá Vàng Nhẫn

Bot Python 3.11+ tự động crawl giá mua/bán vàng nhẫn mỗi phút từ `giavang.org` (DOJI, Bảo Tín Mạnh Hải, Phú Quý), hỗ trợ tra cứu qua Telegram, cấu hình ngưỡng `MIN`/`MAX` riêng cho từng thương hiệu và loại giá, chống gửi lặp và hỗ trợ nhiều người dùng không cần database.

## Tính năng chính

- **Crawl tự động mỗi 60 giây** (cấu hình được trong `config/default_config.json`) bằng `APScheduler` + `httpx` bất đồng bộ.
- **Phân tích HTML thực tế**:
  - Trích xuất giá vàng nhẫn từ khối `.gold-price-box` (`<h2>Giá vàng Nhẫn</h2>` → các thẻ `span.gold-price-label` `"Mua vào"` / `"Bán ra"` và `span.gold-price`).
  - Nếu trang không có mục vàng nhẫn hoặc một chiều để trống/`-`, giữ giá trị là `None` (trống), không lấy nhầm giá vàng miếng hay loại vàng khác.
  - Xử lý lỗi từng nguồn độc lập: 1 nguồn timeout/lỗi HTTP/lỗi HTML không ảnh hưởng 2 nguồn còn lại.
- **Không dùng database**: Toàn bộ giá mới nhất, cấu hình theo từng `chat_id` và trạng thái chống gửi lặp nằm trong RAM (`InMemoryStateStore` với `asyncio.Lock`), nạp mặc định từ `config/default_config.json`.
- **Cảnh báo & chống gửi lặp**:
  - Cảnh báo khi giá `<= MIN` hoặc `>= MAX` (nhập ngưỡng theo định dạng số nguyên `132000`, đơn vị `x1000đ/lượng`).
  - Không gửi lặp lại khi giá tiếp tục nằm trong vùng đã cảnh báo; chỉ reset khi giá quay về vùng bình thường hoặc người dùng đổi ngưỡng / chạy `/reset`.

## Cấu trúc thư mục

```text
giavang/
├── config/
│   └── default_config.json      # Nguồn crawl, chu kỳ, ngưỡng MIN/MAX mặc định
├── src/
│   ├── alert/
│   │   └── engine.py            # Logic kiểm tra ngưỡng & máy trạng thái chống gửi lặp
│   ├── bot/
│   │   ├── formatters.py        # Định dạng tin nhắn HTML
│   │   └── handlers.py          # Lệnh và callback Telegram Bot
│   ├── crawler/
│   │   ├── client.py            # HTTP client bất đồng bộ, cô lập lỗi từng nguồn
│   │   └── parser.py            # BeautifulSoup4 parser giá vàng nhẫn
│   ├── store/
│   │   └── memory_store.py      # Lưu trữ trong RAM cho nhiều người dùng
│   ├── config_loader.py         # Đọc .env và validate config JSON
│   ├── models.py                # Data models
│   └── scheduler.py             # APScheduler job mỗi phút + gửi cảnh báo
├── tests/
│   └── test_parser_and_alert.py # Unit tests cho parser, multi-user & anti-repeat
├── main.py                      # Entrypoint
├── requirements.txt
└── .env.example
```

## Yêu cầu môi trường & Cài đặt

1. Cài đặt **Python 3.11+**.
2. Tạo và kích hoạt virtual environment (Windows PowerShell):

```powershell
cd e:\Project\giavang
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

3. Cài đặt các thư viện phụ thuộc:

```powershell
pip install -r requirements.txt
```

4. Tạo file `.env` từ `.env.example` và điền `TELEGRAM_BOT_TOKEN` lấy từ `@BotFather`:

```powershell
Copy-Item .env.example .env
```

Nội dung `.env`:

```env
TELEGRAM_BOT_TOKEN=123456789:ABCdef...
CONFIG_PATH=config/default_config.json
ALLOWED_CHAT_IDS=
LOG_LEVEL=INFO
```

> Lưu ý: Để trống `ALLOWED_CHAT_IDS` nếu muốn cho phép mọi người dùng Telegram sử dụng bot (mỗi `chat_id` có cấu hình riêng trong RAM). Nếu muốn giới hạn, điền các `chat_id` phân cách bởi dấu phẩy.

5. (Tùy chọn) Chỉnh sửa ngưỡng mặc định trong `config/default_config.json` (đơn vị `x1000đ/lượng`, ví dụ `132000`).

## Chạy Bot và Kiểm thử

Chạy bot:

```powershell
python main.py
```

Chạy unit tests:

```powershell
python -m unittest discover -s tests -v
```

## Danh sách lệnh Telegram Bot

- `/start` — Khởi tạo tài khoản theo cấu hình mặc định và bật cảnh báo.
- `/gia` hoặc `/price` — Tra cứu giá mua/bán vàng nhẫn của cả 3 thương hiệu.
- `/gia <doji|btmh|phuquy>` — Tra cứu riêng một thương hiệu.
- `/config` — Xem cấu hình ngưỡng MIN/MAX riêng của bạn.
- `/setmin <brand> <buy|sell> <132000|off>` — Đặt hoặc xóa ngưỡng MIN (ví dụ: `/setmin doji buy 132000`).
- `/setmax <brand> <buy|sell> <132000|off>` — Đặt hoặc xóa ngưỡng MAX (ví dụ: `/setmax phuquy sell 138000`).
- `/alert <on|off>` — Bật hoặc tắt nhận cảnh báo tự động.
- `/reset` — Khôi phục toàn bộ ngưỡng của bạn về mặc định trong `config/default_config.json`.
- `/status` — Xem thời điểm crawl gần nhất, trạng thái từng nguồn và số người dùng trong RAM.
- `/help` — Xem hướng dẫn sử dụng.
