"""Engine kiểm tra chạm ngưỡng MIN/MAX và chống gửi lặp theo máy trạng thái."""

from __future__ import annotations

from datetime import datetime

from src.models import (
    AlertNotification,
    AlertTrackerState,
    AlertZone,
    GoldRingPrice,
    PriceType,
    ThresholdPair,
)


def evaluate_price_against_threshold(
    *,
    chat_id: int,
    price_data: GoldRingPrice,
    price_type: PriceType,
    threshold: ThresholdPair,
    state: AlertTrackerState,
    hysteresis: int,
    now: datetime,
) -> AlertNotification | None:
    """
    Đánh giá một loại giá (buy/sell) của một thương hiệu cho một người dùng.
    Trả về AlertNotification nếu chuyển sang trạng thái chạm ngưỡng mới;
    trả về None nếu bình thường, giá trống, hoặc đang nằm trong vùng đã cảnh báo.
    """
    current_price = (
        price_data.buy_price if price_type is PriceType.BUY else price_data.sell_price
    )
    if current_price is None:
        return None

    min_p = threshold.min_price
    max_p = threshold.max_price

    if min_p is not None and current_price <= min_p:
        target_zone = AlertZone.BELOW_MIN
        triggered_threshold = min_p
    elif max_p is not None and current_price >= max_p:
        target_zone = AlertZone.ABOVE_MAX
        triggered_threshold = max_p
    else:
        triggered_threshold = None
        if state.zone is AlertZone.BELOW_MIN and min_p is not None:
            target_zone = (
                AlertZone.NORMAL
                if current_price > min_p + hysteresis
                else AlertZone.BELOW_MIN
            )
        elif state.zone is AlertZone.ABOVE_MAX and max_p is not None:
            target_zone = (
                AlertZone.NORMAL
                if current_price < max_p - hysteresis
                else AlertZone.ABOVE_MAX
            )
        else:
            target_zone = AlertZone.NORMAL

    if target_zone is state.zone:
        return None

    state.zone = target_zone
    if target_zone in (AlertZone.BELOW_MIN, AlertZone.ABOVE_MAX):
        assert triggered_threshold is not None
        state.last_alert_price = current_price
        state.last_alert_threshold = triggered_threshold
        state.last_alert_at = now
        return AlertNotification(
            chat_id=chat_id,
            brand=price_data.brand,
            brand_name=price_data.brand_name,
            price_type=price_type,
            triggered_zone=target_zone,
            current_price=current_price,
            threshold_value=triggered_threshold,
            source_updated_at=price_data.source_updated_at,
            fetched_at=price_data.fetched_at,
        )

    return None
