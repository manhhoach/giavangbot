"""Kho lưu trữ trong RAM cho giá vàng, cấu hình người dùng và trạng thái cảnh báo."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Literal

from src.alert.engine import evaluate_price_against_threshold
from src.models import (
    AlertNotification,
    AlertTrackerState,
    AppConfig,
    BrandId,
    CrawlResult,
    GoldRingPrice,
    PriceType,
    ThresholdPair,
    UserConfig,
)

VN_TZ = timezone(timedelta(hours=7))


def _clone_thresholds(
    source: dict[BrandId, dict[PriceType, ThresholdPair]],
) -> dict[BrandId, dict[PriceType, ThresholdPair]]:
    return {
        brand: {
            ptype: pair.clone()
            for ptype, pair in ptype_map.items()
        }
        for brand, ptype_map in source.items()
    }


def _clone_user_config(cfg: UserConfig) -> UserConfig:
    return UserConfig(
        chat_id=cfg.chat_id,
        subscribed=cfg.subscribed,
        thresholds=_clone_thresholds(cfg.thresholds),
        created_at=cfg.created_at,
        updated_at=cfg.updated_at,
    )


class InMemoryStateStore:
    """Lưu toàn bộ state trong RAM (không dùng database), đồng bộ bằng asyncio.Lock."""

    def __init__(self, app_config: AppConfig) -> None:
        self._app_config = app_config
        self._lock = asyncio.Lock()
        self._latest_prices: dict[BrandId, GoldRingPrice] = {}
        self._last_crawl_results: dict[BrandId, CrawlResult] = {}
        self._last_crawl_at: datetime | None = None
        self._user_configs: dict[int, UserConfig] = {}
        self._alert_states: dict[tuple[int, BrandId, PriceType], AlertTrackerState] = {}

    def _get_or_create_user_unlocked(
        self,
        chat_id: int,
        *,
        subscribe_if_new: bool = True,
    ) -> UserConfig:
        existing = self._user_configs.get(chat_id)
        if existing is not None:
            return existing
        now = datetime.now(VN_TZ)
        created = UserConfig(
            chat_id=chat_id,
            subscribed=subscribe_if_new,
            thresholds=_clone_thresholds(self._app_config.default_thresholds),
            created_at=now,
            updated_at=now,
        )
        self._user_configs[chat_id] = created
        return created

    def _clear_user_alert_states_unlocked(
        self,
        chat_id: int,
        brand: BrandId | None = None,
        price_type: PriceType | None = None,
    ) -> None:
        keys_to_delete = [
            key
            for key in self._alert_states
            if key[0] == chat_id
            and (brand is None or key[1] is brand)
            and (price_type is None or key[2] is price_type)
        ]
        for key in keys_to_delete:
            del self._alert_states[key]

    async def ensure_user(self, chat_id: int, *, subscribe_if_new: bool = True) -> UserConfig:
        """Đảm bảo người dùng có cấu hình trong RAM (khởi tạo từ file config mặc định nếu chưa có)."""
        async with self._lock:
            cfg = self._get_or_create_user_unlocked(
                chat_id, subscribe_if_new=subscribe_if_new
            )
            return _clone_user_config(cfg)

    async def get_user_config(self, chat_id: int) -> UserConfig:
        """Lấy bản sao cấu hình hiện tại của một người dùng."""
        return await self.ensure_user(chat_id, subscribe_if_new=True)

    async def set_threshold(
        self,
        chat_id: int,
        brand: BrandId,
        price_type: PriceType,
        bound: Literal["min", "max"],
        value: int | None,
    ) -> tuple[bool, str, UserConfig]:
        """Cập nhật MIN hoặc MAX cho một thương hiệu + loại giá của người dùng."""
        if value is not None and value <= 0:
            async with self._lock:
                cfg = self._get_or_create_user_unlocked(chat_id)
                return False, "Giá ngưỡng phải là số nguyên dương (ví dụ: 132000).", _clone_user_config(cfg)

        async with self._lock:
            cfg = self._get_or_create_user_unlocked(chat_id)
            pair = cfg.thresholds[brand][price_type]
            new_min = value if bound == "min" else pair.min_price
            new_max = value if bound == "max" else pair.max_price

            if new_min is not None and new_max is not None and new_min >= new_max:
                return (
                    False,
                    f"Ngưỡng MIN ({new_min:,}) phải nhỏ hơn ngưỡng MAX ({new_max:,}).",
                    _clone_user_config(cfg),
                )

            pair.min_price = new_min
            pair.max_price = new_max
            cfg.updated_at = datetime.now(VN_TZ)
            # Reset trạng thái chống lặp của cặp này để áp dụng ngay ngưỡng mới
            self._clear_user_alert_states_unlocked(chat_id, brand, price_type)
            return True, "Đã cập nhật ngưỡng thành công.", _clone_user_config(cfg)

    async def set_subscribed(self, chat_id: int, subscribed: bool) -> UserConfig:
        """Bật/tắt nhận cảnh báo cho người dùng."""
        async with self._lock:
            cfg = self._get_or_create_user_unlocked(chat_id, subscribe_if_new=subscribed)
            cfg.subscribed = subscribed
            cfg.updated_at = datetime.now(VN_TZ)
            if subscribed:
                self._clear_user_alert_states_unlocked(chat_id)
            return _clone_user_config(cfg)

    async def reset_user_config(self, chat_id: int) -> UserConfig:
        """Khôi phục cấu hình của người dùng về giá trị mặc định từ file config."""
        async with self._lock:
            now = datetime.now(VN_TZ)
            cfg = self._get_or_create_user_unlocked(chat_id)
            cfg.thresholds = _clone_thresholds(self._app_config.default_thresholds)
            cfg.subscribed = True
            cfg.updated_at = now
            self._clear_user_alert_states_unlocked(chat_id)
            return _clone_user_config(cfg)

    async def process_crawl_results(
        self,
        results: dict[BrandId, CrawlResult],
    ) -> list[AlertNotification]:
        """Cập nhật giá crawl mới nhất vào RAM và đánh giá cảnh báo cho tất cả người dùng."""
        now = datetime.now(VN_TZ)
        notifications: list[AlertNotification] = []

        async with self._lock:
            self._last_crawl_at = now
            for brand, res in results.items():
                self._last_crawl_results[brand] = res
                if res.ok and res.price is not None:
                    self._latest_prices[brand] = res.price

            for chat_id, cfg in self._user_configs.items():
                if not cfg.subscribed:
                    continue
                for brand, res in results.items():
                    if not res.ok or res.price is None:
                        continue
                    for ptype in PriceType:
                        key = (chat_id, brand, ptype)
                        tracker = self._alert_states.get(key)
                        if tracker is None:
                            tracker = AlertTrackerState()
                            self._alert_states[key] = tracker

                        note = evaluate_price_against_threshold(
                            chat_id=chat_id,
                            price_data=res.price,
                            price_type=ptype,
                            threshold=cfg.thresholds[brand][ptype],
                            state=tracker,
                            hysteresis=self._app_config.hysteresis,
                            now=now,
                        )
                        if note is not None:
                            notifications.append(note)

        return notifications

    async def get_market_snapshot(
        self,
    ) -> tuple[
        dict[BrandId, GoldRingPrice],
        dict[BrandId, CrawlResult],
        datetime | None,
    ]:
        """Lấy ảnh chụp giá mới nhất và trạng thái crawl từng nguồn."""
        async with self._lock:
            return (
                dict(self._latest_prices),
                dict(self._last_crawl_results),
                self._last_crawl_at,
            )

    async def get_system_stats(self) -> dict[str, int | datetime | None]:
        """Thống kê nhanh phục vụ lệnh /status."""
        async with self._lock:
            total_users = len(self._user_configs)
            active_subscribers = sum(
                1 for u in self._user_configs.values() if u.subscribed
            )
            return {
                "total_users": total_users,
                "active_subscribers": active_subscribers,
                "last_crawl_at": self._last_crawl_at,
            }
