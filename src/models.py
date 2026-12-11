"""Các kiểu dữ liệu dùng chung trong toàn bộ hệ thống."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class BrandId(str, Enum):
    """Định danh chuẩn hóa cho 3 thương hiệu vàng."""

    DOJI = "doji"
    BTMH = "btmh"
    PHUQUY = "phuquy"


class PriceType(str, Enum):
    """Loại giá theo dõi."""

    BUY = "buy"
    SELL = "sell"

    @property
    def label_vi(self) -> str:
        return "Mua vào" if self is PriceType.BUY else "Bán ra"


class AlertZone(str, Enum):
    """Trạng thái vùng giá hiện tại so với ngưỡng của người dùng."""

    NORMAL = "normal"
    BELOW_MIN = "below_min"
    ABOVE_MAX = "above_max"


@dataclass(frozen=True, slots=True)
class SourceConfig:
    """Cấu hình nguồn crawl cho một thương hiệu."""

    brand: BrandId
    name: str
    url: str


@dataclass(slots=True)
class ThresholdPair:
    """Cặp ngưỡng MIN/MAX (đơn vị x1000đ/lượng, ví dụ 132000)."""

    min_price: int | None = None
    max_price: int | None = None

    def clone(self) -> ThresholdPair:
        return ThresholdPair(min_price=self.min_price, max_price=self.max_price)


@dataclass(frozen=True, slots=True)
class AppConfig:
    """Cấu hình toàn cục đọc từ .env và file config mặc định."""

    telegram_bot_token: str
    config_path: str
    log_level: str
    allowed_chat_ids: frozenset[int]
    crawl_interval_seconds: int
    request_timeout_seconds: float
    hysteresis: int
    sources: dict[BrandId, SourceConfig]
    default_thresholds: dict[BrandId, dict[PriceType, ThresholdPair]]


@dataclass(frozen=True, slots=True)
class GoldRingPrice:
    """Giá vàng nhẫn crawl được tại một thời điểm (đơn vị x1000đ/lượng)."""

    brand: BrandId
    brand_name: str
    source_url: str
    buy_price: int | None
    sell_price: int | None
    unit: str
    source_updated_at: str | None
    fetched_at: datetime


@dataclass(frozen=True, slots=True)
class CrawlResult:
    """Kết quả crawl độc lập cho một thương hiệu."""

    brand: BrandId
    brand_name: str
    ok: bool
    price: GoldRingPrice | None = None
    error: str | None = None
    fetched_at: datetime | None = None


@dataclass(slots=True)
class UserConfig:
    """Cấu hình theo dõi riêng của từng người dùng trong RAM."""

    chat_id: int
    subscribed: bool
    thresholds: dict[BrandId, dict[PriceType, ThresholdPair]]
    created_at: datetime
    updated_at: datetime


@dataclass(slots=True)
class AlertTrackerState:
    """Trạng thái chống gửi lặp cho một bộ (chat_id, brand, price_type)."""

    zone: AlertZone = AlertZone.NORMAL
    last_alert_price: int | None = None
    last_alert_threshold: int | None = None
    last_alert_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class AlertNotification:
    """Thông báo cảnh báo cần gửi cho một người dùng."""

    chat_id: int
    brand: BrandId
    brand_name: str
    price_type: PriceType
    triggered_zone: AlertZone
    current_price: int
    threshold_value: int
    source_updated_at: str | None
    fetched_at: datetime
    extra_note: str = field(default="")
