"""Điểm khởi chạy Telegram Bot theo dõi và cảnh báo giá vàng nhẫn."""

from __future__ import annotations

import asyncio
import logging
import sys

from telegram import BotCommand
from telegram.ext import Application

from src.bot.handlers import BotHandlers, register_handlers
from src.config_loader import ConfigError, load_app_config
from src.crawler.client import PriceCrawler
from src.scheduler import CrawlSchedulerService
from src.store.memory_store import InMemoryStateStore


def _configure_logging(level_name: str) -> None:
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    # Giảm log thừa từ httpx khi chạy mỗi phút
    logging.getLogger("httpx").setLevel(logging.WARNING)


def build_application() -> Application:
    """Khởi tạo toàn bộ thành phần và nối vòng đời của bot."""
    app_config = load_app_config()
    _configure_logging(app_config.log_level)

    store = InMemoryStateStore(app_config)
    crawler = PriceCrawler(
        sources=app_config.sources,
        timeout_seconds=app_config.request_timeout_seconds,
    )

    service_holder: dict[str, CrawlSchedulerService] = {}

    async def manual_crawl_trigger() -> None:
        service = service_holder.get("service")
        if service is not None:
            await service.run_once()

    async def post_init(application: Application) -> None:
        service = CrawlSchedulerService(
            crawler=crawler,
            store=store,
            bot=application.bot,
            interval_seconds=app_config.crawl_interval_seconds,
        )
        service_holder["service"] = service

        await application.bot.set_my_commands(
            [
                BotCommand("gia", "Tra cứu giá vàng nhẫn mới nhất"),
                BotCommand("config", "Xem ngưỡng MIN/MAX của bạn"),
                BotCommand("setmin", "Đặt ngưỡng MIN (/setmin doji buy 132000)"),
                BotCommand("setmax", "Đặt ngưỡng MAX (/setmax doji sell 138000)"),
                BotCommand("alert", "Bật/tắt cảnh báo (/alert on|off)"),
                BotCommand("reset", "Khôi phục cấu hình mặc định"),
                BotCommand("status", "Kiểm tra trạng thái các nguồn crawl"),
                BotCommand("help", "Hướng dẫn sử dụng"),
            ]
        )

        # Crawl lần đầu ngay khi khởi động để có dữ liệu tức thì
        await service.run_once()
        service.start()

    async def post_shutdown(application: Application) -> None:
        service = service_holder.get("service")
        if service is not None:
            service.stop()

    application = (
        Application.builder()
        .token(app_config.telegram_bot_token)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )

    handlers = BotHandlers(
        app_config=app_config,
        store=store,
        on_manual_crawl=manual_crawl_trigger,
    )
    register_handlers(application, handlers)
    return application


def _ensure_event_loop() -> None:
    """Python 3.14+ không tự tạo event loop trong asyncio.get_event_loop()."""
    try:
        asyncio.get_event_loop()
    except RuntimeError:
        asyncio.set_event_loop(asyncio.new_event_loop())


def main() -> None:
    try:
        application = build_application()
    except ConfigError as exc:
        print(f"[CONFIG ERROR] {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    _ensure_event_loop()
    application.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
