"""Định dạng tin nhắn Telegram (HTML) cho bảng giá, cấu hình và cảnh báo."""

from __future__ import annotations

import html
from datetime import datetime

from src.models import (
    AlertNotification,
    AlertZone,
    AppConfig,
    BrandId,
    CrawlResult,
    GoldRingPrice,
    PriceType,
    UserConfig,
)


def format_price_dot(value: int | None) -> str:
    """Định dạng số nguyên 132500 -> '132.500', None -> 'Trống'."""
    if value is None:
        return "<i>Trống</i>"
    return f"{value:,}".replace(",", ".")


def format_threshold_raw(value: int | None) -> str:
    """Định dạng ngưỡng ở dạng số nguyên (132000) để user dễ sao chép nhập lại."""
    return str(value) if value is not None else "Chưa đặt"


def format_dt(dt: datetime | None) -> str:
    if dt is None:
        return "Chưa có"
    return dt.strftime("%H:%M:%S %d/%m/%Y")


def format_prices_message(
    *,
    app_config: AppConfig,
    latest_prices: dict[BrandId, GoldRingPrice],
    last_results: dict[BrandId, CrawlResult],
    last_crawl_at: datetime | None,
    filter_brand: BrandId | None = None,
) -> str:
    """Tạo nội dung tra cứu giá vàng nhẫn cho 1 hoặc tất cả thương hiệu."""
    brands = [filter_brand] if filter_brand is not None else list(BrandId)
    lines = ["<b>GIÁ VÀNG NHẪN HÔM NAY</b>", "<i>Đơn vị: x1000đ/lượng</i>", ""]

    for brand in brands:
        source = app_config.sources[brand]
        price = latest_prices.get(brand)
        result = last_results.get(brand)

        lines.append(f"<b>{html.escape(source.name)}</b> (<code>{brand.value}</code>)")
        if price is not None:
            buy_str = format_price_dot(price.buy_price)
            sell_str = format_price_dot(price.sell_price)
            lines.append(f"• Mua vào: <b>{buy_str}</b>")
            lines.append(f"• Bán ra: <b>{sell_str}</b>")
            if price.source_updated_at:
                lines.append(f"• Nguồn cập nhật: <code>{html.escape(price.source_updated_at)}</code>")
            lines.append(f"• Crawl lúc: <code>{format_dt(price.fetched_at)}</code>")
        else:
            lines.append("• Chưa có dữ liệu giá vàng nhẫn.")

        if result is not None and not result.ok and result.error:
            lines.append(
                f"• ⚠️ Lỗi lần crawl gần nhất: <code>{html.escape(result.error)}</code>"
            )
        lines.append("")

    lines.append(f"🕒 Chu kỳ crawl gần nhất: <code>{format_dt(last_crawl_at)}</code>")
    return "\n".join(lines).strip()


def format_user_config_message(app_config: AppConfig, user_cfg: UserConfig) -> str:
    """Hiển thị cấu hình ngưỡng MIN/MAX riêng của người dùng."""
    status_label = "ĐANG BẬT" if user_cfg.subscribed else "ĐANG TẮT"
    lines = [
        "<b>CẤU HÌNH CẢNH BÁO CỦA BẠN</b>",
        f"• Trạng thái nhận cảnh báo: <b>{status_label}</b>",
        "• Định dạng giá ngưỡng: <code>132000</code> (x1000đ/lượng)",
        "",
    ]

    for brand in BrandId:
        brand_name = app_config.sources[brand].name
        buy_pair = user_cfg.thresholds[brand][PriceType.BUY]
        sell_pair = user_cfg.thresholds[brand][PriceType.SELL]
        lines.append(f"<b>{html.escape(brand_name)}</b> (<code>{brand.value}</code>)")
        lines.append(
            f"• Mua vào (<code>buy</code>): "
            f"MIN=<code>{format_threshold_raw(buy_pair.min_price)}</code> | "
            f"MAX=<code>{format_threshold_raw(buy_pair.max_price)}</code>"
        )
        lines.append(
            f"• Bán ra (<code>sell</code>): "
            f"MIN=<code>{format_threshold_raw(sell_pair.min_price)}</code> | "
            f"MAX=<code>{format_threshold_raw(sell_pair.max_price)}</code>"
        )
        lines.append("")

    lines.append("<b>Ví dụ chỉnh nhanh:</b>")
    lines.append("<code>/setmin doji buy 132000</code>")
    lines.append("<code>/setmax phuquy sell 138000</code>")
    lines.append("<code>/setmin btmh buy off</code> (xóa ngưỡng)")
    return "\n".join(lines)


def format_alert_message(note: AlertNotification) -> str:
    """Định dạng tin nhắn cảnh báo chạm ngưỡng."""
    if note.triggered_zone is AlertZone.BELOW_MIN:
        title = "📉 CẢNH BÁO CHẠM NGƯỠNG MIN"
        condition_text = f"≤ MIN (<code>{note.threshold_value}</code>)"
    else:
        title = "📈 CẢNH BÁO CHẠM NGƯỠNG MAX"
        condition_text = f"≥ MAX (<code>{note.threshold_value}</code>)"

    lines = [
        f"<b>{title}</b>",
        f"• Thương hiệu: <b>{html.escape(note.brand_name)}</b> (<code>{note.brand.value}</code>)",
        f"• Loại giá: <b>{note.price_type.label_vi}</b> (<code>{note.price_type.value}</code>)",
        f"• Giá hiện tại: <b>{format_price_dot(note.current_price)}</b> x1000đ/lượng (<code>{note.current_price}</code>)",
        f"• Điều kiện kích hoạt: {condition_text}",
    ]
    if note.source_updated_at:
        lines.append(f"• Nguồn cập nhật: <code>{html.escape(note.source_updated_at)}</code>")
    lines.append(f"• Thời điểm ghi nhận: <code>{format_dt(note.fetched_at)}</code>")
    lines.append("")
    lines.append("<i>(Bot sẽ không gửi lặp lại khi giá vẫn duy trì trong vùng ngưỡng này.)</i>")
    return "\n".join(lines)


def format_help_message(crawl_interval_seconds: int) -> str:
    """Nội dung hướng dẫn các lệnh Telegram Bot."""
    return "\n".join(
        [
            "<b>HƯỚNG DẪN SỬ DỤNG BOT GIÁ VÀNG NHẪN</b>",
            f"Bot tự động crawl giá vàng nhẫn mỗi <b>{crawl_interval_seconds} giây</b> từ DOJI, Bảo Tín Mạnh Hải và Phú Quý.",
            "",
            "<b>Các lệnh hỗ trợ:</b>",
            "• /gia (hoặc /price) — Tra cứu giá vàng nhẫn mới nhất",
            "• /gia <code>doji|btmh|phuquy</code> — Tra cứu riêng 1 thương hiệu",
            "• /config — Xem cấu hình MIN/MAX hiện tại của bạn",
            "• /setmin <code>&lt;brand&gt; &lt;buy|sell&gt; &lt;giá|off&gt;</code> — Đặt ngưỡng MIN",
            "• /setmax <code>&lt;brand&gt; &lt;buy|sell&gt; &lt;giá|off&gt;</code> — Đặt ngưỡng MAX",
            "• /alert <code>on|off</code> — Bật hoặc tắt cảnh báo tự động",
            "• /reset — Khôi phục ngưỡng mặc định từ file config",
            "• /status — Xem tình trạng crawl của từng nguồn",
            "",
            "<b>Quy ước nhập liệu:</b>",
            "• Thương hiệu: <code>doji</code>, <code>btmh</code>, <code>phuquy</code>",
            "• Loại giá: <code>buy</code> (mua vào), <code>sell</code> (bán ra)",
            "• Ngưỡng giá: số nguyên dạng <code>132000</code> (đơn vị x1000đ/lượng) hoặc <code>off</code>",
        ]
    )
