"""Điều phối lịch crawl định kỳ bằng APScheduler và gửi cảnh báo qua Telegram."""

from __future__ import annotations

import asyncio
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from telegram import Bot
from telegram.constants import ParseMode
from telegram.error import Forbidden, RetryAfter, TelegramError

from src.bot.formatters import format_alert_message
from src.crawler.client import PriceCrawler, VN_TZ
from src.models import AlertNotification
from src.store.memory_store import InMemoryStateStore

logger = logging.getLogger(__name__)


class CrawlSchedulerService:
    """Chạy job crawl mỗi phút và gửi cảnh báo cho từng người dùng."""

    def __init__(
        self,
        *,
        crawler: PriceCrawler,
        store: InMemoryStateStore,
        bot: Bot,
        interval_seconds: int,
    ) -> None:
        self._crawler = crawler
        self._store = store
        self._bot = bot
        self._interval_seconds = interval_seconds
        self._job_lock = asyncio.Lock()
        self._scheduler = AsyncIOScheduler(timezone=VN_TZ)

    async def _send_notification(self, note: AlertNotification) -> None:
        text = format_alert_message(note)
        try:
            await self._bot.send_message(
                chat_id=note.chat_id,
                text=text,
                parse_mode=ParseMode.HTML,
            )
        except Forbidden:
            logger.warning(
                "Người dùng chat_id=%s đã chặn bot; tự động tắt cảnh báo.",
                note.chat_id,
            )
            await self._store.set_subscribed(note.chat_id, False)
        except RetryAfter as exc:
            delay = float(exc.retry_after) + 0.5
            logger.warning("Telegram rate limit, chờ %.1fs cho chat_id=%s", delay, note.chat_id)
            await asyncio.sleep(delay)
            try:
                await self._bot.send_message(
                    chat_id=note.chat_id,
                    text=text,
                    parse_mode=ParseMode.HTML,
                )
            except TelegramError as retry_exc:
                logger.error(
                    "Gửi cảnh báo thất bại sau RetryAfter (chat_id=%s): %s",
                    note.chat_id,
                    retry_exc,
                )
        except TelegramError as exc:
            logger.error("Lỗi gửi cảnh báo tới chat_id=%s: %s", note.chat_id, exc)

    async def run_once(self) -> None:
        """Thực hiện 1 chu kỳ crawl + kiểm tra ngưỡng + gửi cảnh báo (không chồng chéo)."""
        if self._job_lock.locked():
            logger.debug("Chu kỳ crawl trước chưa xong, bỏ qua lượt gọi chồng chéo.")
            return

        async with self._job_lock:
            results = await self._crawler.fetch_all()
            for brand, res in results.items():
                if res.ok and res.price is not None:
                    logger.info(
                        "[%s] OK | buy=%s | sell=%s | updated=%s",
                        brand.value,
                        res.price.buy_price,
                        res.price.sell_price,
                        res.price.source_updated_at,
                    )
                else:
                    logger.warning("[%s] FAIL | error=%s", brand.value, res.error)

            notifications = await self._store.process_crawl_results(results)
            if notifications:
                await asyncio.gather(
                    *(self._send_notification(note) for note in notifications),
                    return_exceptions=True,
                )

    def start(self) -> None:
        """Khởi động APScheduler theo chu kỳ cấu hình."""
        self._scheduler.add_job(
            self.run_once,
            trigger=IntervalTrigger(seconds=self._interval_seconds),
            id="crawl_gold_ring_prices",
            name="Crawl giá vàng nhẫn mỗi phút",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=30,
            replace_existing=True,
        )
        self._scheduler.start()
        logger.info("APScheduler đã khởi động với chu kỳ %ss.", self._interval_seconds)

    def stop(self) -> None:
        """Dừng APScheduler an toàn khi tắt bot."""
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)
            logger.info("APScheduler đã dừng.")
