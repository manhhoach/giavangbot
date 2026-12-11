"""Telegram Bot handlers cho tra cứu giá và cấu hình ngưỡng nhiều người dùng."""

from __future__ import annotations

import html
import re
from typing import Awaitable, Callable, Literal

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
)

from src.bot.formatters import (
    format_dt,
    format_help_message,
    format_prices_message,
    format_user_config_message,
)
from src.models import AppConfig, BrandId, PriceType
from src.store.memory_store import InMemoryStateStore

_BRAND_ALIASES: dict[str, BrandId] = {
    "doji": BrandId.DOJI,
    "btmh": BrandId.BTMH,
    "bao-tin-manh-hai": BrandId.BTMH,
    "baotinmanhhai": BrandId.BTMH,
    "manhhai": BrandId.BTMH,
    "phuquy": BrandId.PHUQUY,
    "phu-quy": BrandId.PHUQUY,
}

_PRICE_TYPE_ALIASES: dict[str, PriceType] = {
    "buy": PriceType.BUY,
    "mua": PriceType.BUY,
    "muavao": PriceType.BUY,
    "mua-vao": PriceType.BUY,
    "sell": PriceType.SELL,
    "ban": PriceType.SELL,
    "banra": PriceType.SELL,
    "ban-ra": PriceType.SELL,
}

_CLEAR_TOKENS = {"off", "none", "null", "xoa", "clear"}
_DIGITS_RE = re.compile(r"^\d+$")


def parse_brand(token: str) -> BrandId | None:
    return _BRAND_ALIASES.get(token.strip().lower())


def parse_price_type(token: str) -> PriceType | None:
    return _PRICE_TYPE_ALIASES.get(token.strip().lower())


def parse_threshold_input(token: str) -> tuple[bool, int | None, str]:
    """
    Parse giá ngưỡng người dùng nhập theo định dạng số nguyên 132000 hoặc 'off'.
    Trả về (ok, value_or_none, error_message).
    """
    cleaned = token.strip().lower()
    if cleaned in _CLEAR_TOKENS:
        return True, None, ""
    if not _DIGITS_RE.match(cleaned):
        return (
            False,
            None,
            "Giá ngưỡng phải là số nguyên dạng <code>132000</code> (đơn vị x1000đ/lượng) hoặc <code>off</code>.",
        )
    value = int(cleaned)
    if value <= 0:
        return False, None, "Giá ngưỡng phải lớn hơn 0 (ví dụ: <code>132000</code>)."
    return True, value, ""


def _build_main_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🔄 Làm mới giá", callback_data="action:refresh_price"),
                InlineKeyboardButton("⚙️ Cấu hình của tôi", callback_data="action:show_config"),
            ]
        ]
    )


class BotHandlers:
    """Tập hợp handler của bot, giữ tham chiếu tới AppConfig và InMemoryStateStore."""

    def __init__(
        self,
        app_config: AppConfig,
        store: InMemoryStateStore,
        on_manual_crawl: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._config = app_config
        self._store = store
        self._on_manual_crawl = on_manual_crawl

    def _is_authorized(self, chat_id: int) -> bool:
        if not self._config.allowed_chat_ids:
            return True
        return chat_id in self._config.allowed_chat_ids

    async def _guard_access(self, update: Update) -> int | None:
        chat = update.effective_chat
        if chat is None:
            return None
        if not self._is_authorized(chat.id):
            if update.effective_message:
                await update.effective_message.reply_text(
                    "Bạn không có quyền truy cập bot này."
                )
            return None
        return chat.id

    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        chat_id = await self._guard_access(update)
        if chat_id is None or update.effective_message is None:
            return

        await self._store.ensure_user(chat_id, subscribe_if_new=True)
        welcome = "\n".join(
            [
                "<b>Chào mừng bạn đến với Bot theo dõi giá vàng nhẫn!</b>",
                "Tài khoản của bạn đã được khởi tạo với cấu hình ngưỡng mặc định từ file config và bật cảnh báo tự động.",
                "",
                format_help_message(self._config.crawl_interval_seconds),
            ]
        )
        await update.effective_message.reply_text(
            welcome,
            parse_mode=ParseMode.HTML,
            reply_markup=_build_main_keyboard(),
        )

    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        chat_id = await self._guard_access(update)
        if chat_id is None or update.effective_message is None:
            return
        await update.effective_message.reply_text(
            format_help_message(self._config.crawl_interval_seconds),
            parse_mode=ParseMode.HTML,
        )

    async def cmd_price(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        chat_id = await self._guard_access(update)
        if chat_id is None or update.effective_message is None:
            return

        await self._store.ensure_user(chat_id, subscribe_if_new=True)
        filter_brand: BrandId | None = None
        if context.args:
            filter_brand = parse_brand(context.args[0])
            if filter_brand is None:
                await update.effective_message.reply_text(
                    "Thương hiệu không hợp lệ. Dùng: <code>doji</code>, <code>btmh</code> hoặc <code>phuquy</code>.",
                    parse_mode=ParseMode.HTML,
                )
                return

        latest_prices, last_results, last_crawl_at = await self._store.get_market_snapshot()
        if not last_results and self._on_manual_crawl is not None:
            await self._on_manual_crawl()
            latest_prices, last_results, last_crawl_at = await self._store.get_market_snapshot()

        text = format_prices_message(
            app_config=self._config,
            latest_prices=latest_prices,
            last_results=last_results,
            last_crawl_at=last_crawl_at,
            filter_brand=filter_brand,
        )
        await update.effective_message.reply_text(
            text,
            parse_mode=ParseMode.HTML,
            reply_markup=_build_main_keyboard(),
        )

    async def cmd_config(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        chat_id = await self._guard_access(update)
        if chat_id is None or update.effective_message is None:
            return
        user_cfg = await self._store.get_user_config(chat_id)
        await update.effective_message.reply_text(
            format_user_config_message(self._config, user_cfg),
            parse_mode=ParseMode.HTML,
        )

    async def _handle_set_bound(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
        bound: Literal["min", "max"],
    ) -> None:
        chat_id = await self._guard_access(update)
        if chat_id is None or update.effective_message is None:
            return

        cmd_name = "/setmin" if bound == "min" else "/setmax"
        args = context.args or []
        if len(args) != 3:
            await update.effective_message.reply_text(
                f"Cú pháp đúng: <code>{cmd_name} &lt;doji|btmh|phuquy&gt; &lt;buy|sell&gt; &lt;132000|off&gt;</code>",
                parse_mode=ParseMode.HTML,
            )
            return

        brand = parse_brand(args[0])
        if brand is None:
            await update.effective_message.reply_text(
                "Thương hiệu không hợp lệ. Chọn: <code>doji</code>, <code>btmh</code>, <code>phuquy</code>.",
                parse_mode=ParseMode.HTML,
            )
            return

        ptype = parse_price_type(args[1])
        if ptype is None:
            await update.effective_message.reply_text(
                "Loại giá không hợp lệ. Chọn: <code>buy</code> (mua vào) hoặc <code>sell</code> (bán ra).",
                parse_mode=ParseMode.HTML,
            )
            return

        ok_parse, parsed_val, err_msg = parse_threshold_input(args[2])
        if not ok_parse:
            await update.effective_message.reply_text(err_msg, parse_mode=ParseMode.HTML)
            return

        ok_save, message, user_cfg = await self._store.set_threshold(
            chat_id=chat_id,
            brand=brand,
            price_type=ptype,
            bound=bound,
            value=parsed_val,
        )
        if not ok_save:
            await update.effective_message.reply_text(
                f"⚠️ {html.escape(message)}",
                parse_mode=ParseMode.HTML,
            )
            return

        val_label = str(parsed_val) if parsed_val is not None else "Đã xóa (off)"
        brand_name = self._config.sources[brand].name
        await update.effective_message.reply_text(
            "\n".join(
                [
                    f"✅ Đã cập nhật <b>{bound.upper()}</b> cho <b>{html.escape(brand_name)}</b> ({ptype.label_vi}): <code>{val_label}</code>",
                    "",
                    format_user_config_message(self._config, user_cfg),
                ]
            ),
            parse_mode=ParseMode.HTML,
        )

    async def cmd_setmin(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self._handle_set_bound(update, context, "min")

    async def cmd_setmax(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self._handle_set_bound(update, context, "max")

    async def cmd_alert(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        chat_id = await self._guard_access(update)
        if chat_id is None or update.effective_message is None:
            return

        args = context.args or []
        if len(args) != 1 or args[0].strip().lower() not in {"on", "off"}:
            await update.effective_message.reply_text(
                "Cú pháp đúng: <code>/alert on</code> hoặc <code>/alert off</code>",
                parse_mode=ParseMode.HTML,
            )
            return

        enable = args[0].strip().lower() == "on"
        await self._store.set_subscribed(chat_id, enable)
        status = "BẬT" if enable else "TẮT"
        await update.effective_message.reply_text(
            f"✅ Đã <b>{status}</b> nhận cảnh báo tự động cho tài khoản của bạn.",
            parse_mode=ParseMode.HTML,
        )

    async def cmd_reset(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        chat_id = await self._guard_access(update)
        if chat_id is None or update.effective_message is None:
            return

        user_cfg = await self._store.reset_user_config(chat_id)
        await update.effective_message.reply_text(
            "\n".join(
                [
                    "♻️ Đã khôi phục cấu hình về mặc định từ file config.",
                    "",
                    format_user_config_message(self._config, user_cfg),
                ]
            ),
            parse_mode=ParseMode.HTML,
        )

    async def cmd_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        chat_id = await self._guard_access(update)
        if chat_id is None or update.effective_message is None:
            return

        stats = await self._store.get_system_stats()
        _, last_results, last_crawl_at = await self._store.get_market_snapshot()
        lines = [
            "<b>TRẠNG THÁI HỆ THỐNG</b>",
            f"• Chu kỳ crawl: <code>{self._config.crawl_interval_seconds}s</code>",
            f"• Lần crawl gần nhất: <code>{format_dt(last_crawl_at)}</code>",
            f"• Người dùng trong RAM: <code>{stats['total_users']}</code> (đang bật cảnh báo: <code>{stats['active_subscribers']}</code>)",
            "",
            "<b>Trạng thái từng nguồn:</b>",
        ]
        for brand in BrandId:
            source = self._config.sources[brand]
            res = last_results.get(brand)
            if res is None:
                lines.append(f"• {html.escape(source.name)}: <i>Chưa crawl</i>")
            elif res.ok:
                lines.append(
                    f"• {html.escape(source.name)}: ✅ OK (<code>{format_dt(res.fetched_at)}</code>)"
                )
            else:
                err_txt = html.escape(res.error or "Lỗi không xác định")
                lines.append(f"• {html.escape(source.name)}: ❌ {err_txt}")

        await update.effective_message.reply_text(
            "\n".join(lines),
            parse_mode=ParseMode.HTML,
        )

    async def on_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        if query is None:
            return
        chat_id = await self._guard_access(update)
        if chat_id is None:
            await query.answer()
            return

        await query.answer()
        data = query.data or ""
        if data == "action:refresh_price":
            if self._on_manual_crawl is not None:
                await self._on_manual_crawl()
            latest_prices, last_results, last_crawl_at = await self._store.get_market_snapshot()
            text = format_prices_message(
                app_config=self._config,
                latest_prices=latest_prices,
                last_results=last_results,
                last_crawl_at=last_crawl_at,
            )
            if query.message:
                await query.message.reply_text(
                    text,
                    parse_mode=ParseMode.HTML,
                    reply_markup=_build_main_keyboard(),
                )
        elif data == "action:show_config":
            user_cfg = await self._store.get_user_config(chat_id)
            if query.message:
                await query.message.reply_text(
                    format_user_config_message(self._config, user_cfg),
                    parse_mode=ParseMode.HTML,
                )


def register_handlers(application: Application, handlers: BotHandlers) -> None:
    """Đăng ký toàn bộ command và callback handler cho Telegram Application."""
    application.add_handler(CommandHandler("start", handlers.cmd_start))
    application.add_handler(CommandHandler("help", handlers.cmd_help))
    application.add_handler(CommandHandler(["gia", "price"], handlers.cmd_price))
    application.add_handler(CommandHandler("config", handlers.cmd_config))
    application.add_handler(CommandHandler("setmin", handlers.cmd_setmin))
    application.add_handler(CommandHandler("setmax", handlers.cmd_setmax))
    application.add_handler(CommandHandler("alert", handlers.cmd_alert))
    application.add_handler(CommandHandler("reset", handlers.cmd_reset))
    application.add_handler(CommandHandler("status", handlers.cmd_status))
    application.add_handler(CallbackQueryHandler(handlers.on_callback))
