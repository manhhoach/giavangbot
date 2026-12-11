"""Unit tests cho parser HTML vàng nhẫn, kho RAM nhiều người dùng và chống gửi lặp."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import unittest

from src.crawler.parser import ParseError, parse_gold_ring_html, parse_price_value
from src.models import (
    AlertZone,
    AppConfig,
    BrandId,
    CrawlResult,
    GoldRingPrice,
    PriceType,
    SourceConfig,
    ThresholdPair,
)
from src.store.memory_store import InMemoryStateStore

VN_TZ = timezone(timedelta(hours=7))


def _make_sample_config() -> AppConfig:
    sources = {
        BrandId.DOJI: SourceConfig(
            brand=BrandId.DOJI, name="DOJI", url="https://giavang.org/trong-nuoc/doji/"
        ),
        BrandId.BTMH: SourceConfig(
            brand=BrandId.BTMH,
            name="Bảo Tín Mạnh Hải",
            url="https://giavang.org/trong-nuoc/bao-tin-manh-hai/",
        ),
        BrandId.PHUQUY: SourceConfig(
            brand=BrandId.PHUQUY,
            name="Phú Quý",
            url="https://giavang.org/trong-nuoc/phu-quy/",
        ),
    }
    defaults = {
        brand: {
            PriceType.BUY: ThresholdPair(min_price=130000, max_price=138000),
            PriceType.SELL: ThresholdPair(min_price=133000, max_price=141000),
        }
        for brand in BrandId
    }
    return AppConfig(
        telegram_bot_token="test-token",
        config_path="config/default_config.json",
        log_level="INFO",
        allowed_chat_ids=frozenset(),
        crawl_interval_seconds=60,
        request_timeout_seconds=15.0,
        hysteresis=0,
        sources=sources,
        default_thresholds=defaults,
    )


class ParserTests(unittest.TestCase):
    def test_parse_price_value(self) -> None:
        self.assertEqual(parse_price_value("132.500"), 132500)
        self.assertEqual(parse_price_value("136.000"), 136000)
        self.assertIsNone(parse_price_value("-"))
        self.assertIsNone(parse_price_value(""))
        with self.assertRaises(ParseError):
            parse_price_value("132.5")

    def test_parse_gold_ring_from_price_box_ignores_gold_bar(self) -> None:
        html = """
        <h1 class="box-headline highlight">Giá vàng BTMH<small> Cập nhật lúc 19:20:03 09/12/2026</small></h1>
        <div class="gold-price-box">
            <h2><span class="gold-icon-vm"></span>Giá vàng Miếng</h2>
            <div class="row">
                <div class="col-6"><div><span class="gold-price-label">Mua vào</span><span class="gold-price">135.000 <small class="gold-unit">x1000đ/lượng</small></span></div></div>
                <div class="col-6"><div><span class="gold-price-label">Bán ra</span><span class="gold-price">139.000 <small class="gold-unit">x1000đ/lượng</small></span></div></div>
            </div>
            <h2><span class="gold-icon-vn"></span>Giá vàng Nhẫn</h2>
            <div class="row">
                <div class="col-6"><div><span class="gold-price-label">Mua vào</span><span class="gold-price">132.500 <small class="gold-unit">x1000đ/lượng</small></span></div></div>
                <div class="col-6"><div><span class="gold-price-label">Bán ra</span><span class="gold-price">132.500 <small class="gold-unit">x1000đ/lượng</small></span></div></div>
            </div>
        </div>
        """
        cfg = _make_sample_config()
        parsed = parse_gold_ring_html(html, cfg.sources[BrandId.BTMH], datetime.now(VN_TZ))
        self.assertEqual(parsed.buy_price, 132500)
        self.assertEqual(parsed.sell_price, 132500)
        self.assertEqual(parsed.source_updated_at, "19:20:03 09/12/2026")

    def test_missing_ring_section_leaves_none_not_gold_bar(self) -> None:
        html = """
        <div class="gold-price-box">
            <h2><span class="gold-icon-vm"></span>Giá vàng Miếng</h2>
            <div class="row">
                <div class="col-6"><div><span class="gold-price-label">Mua vào</span><span class="gold-price">135.000 <small class="gold-unit">x1000đ/lượng</small></span></div></div>
                <div class="col-6"><div><span class="gold-price-label">Bán ra</span><span class="gold-price">139.000 <small class="gold-unit">x1000đ/lượng</small></span></div></div>
            </div>
        </div>
        <table class="table"><tbody><tr><th>Vàng trang sức 24K</th><td>130.000</td><td>135.000</td></tr></tbody></table>
        """
        cfg = _make_sample_config()
        parsed = parse_gold_ring_html(html, cfg.sources[BrandId.DOJI], datetime.now(VN_TZ))
        self.assertIsNone(parsed.buy_price)
        self.assertIsNone(parsed.sell_price)


class StoreAndAlertTests(unittest.IsolatedAsyncioTestCase):
    async def test_multi_user_isolation_and_anti_repeat(self) -> None:
        cfg = _make_sample_config()
        store = InMemoryStateStore(cfg)

        await store.ensure_user(1001)
        await store.ensure_user(1002)
        ok, _, _ = await store.set_threshold(1001, BrandId.DOJI, PriceType.BUY, "min", 131000)
        self.assertTrue(ok)

        now = datetime.now(VN_TZ)

        def make_result(buy: int, sell: int) -> dict[BrandId, CrawlResult]:
            return {
                BrandId.DOJI: CrawlResult(
                    brand=BrandId.DOJI,
                    brand_name="DOJI",
                    ok=True,
                    price=GoldRingPrice(
                        brand=BrandId.DOJI,
                        brand_name="DOJI",
                        source_url=cfg.sources[BrandId.DOJI].url,
                        buy_price=buy,
                        sell_price=sell,
                        unit="x1000đ/lượng",
                        source_updated_at="19:20:03 09/12/2026",
                        fetched_at=now,
                    ),
                    fetched_at=now,
                )
            }

        # Lần 1: buy=130500 <= 131000 (chỉ user 1001 chạm ngưỡng MIN; user 1002 vẫn là 130000)
        alerts_1 = await store.process_crawl_results(make_result(130500, 135000))
        self.assertEqual(len(alerts_1), 1)
        self.assertEqual(alerts_1[0].chat_id, 1001)
        self.assertEqual(alerts_1[0].triggered_zone, AlertZone.BELOW_MIN)

        # Lần 2: giá vẫn ở 130500 -> chống gửi lặp, không phát sinh alert
        alerts_2 = await store.process_crawl_results(make_result(130500, 135000))
        self.assertEqual(alerts_2, [])

        # Lần 3: giá hồi về 132000 (bình thường) -> reset trạng thái
        alerts_3 = await store.process_crawl_results(make_result(132000, 135000))
        self.assertEqual(alerts_3, [])

        # Lần 4: giảm lại 130800 -> cảnh báo lại cho user 1001
        alerts_4 = await store.process_crawl_results(make_result(130800, 135000))
        self.assertEqual(len(alerts_4), 1)
        self.assertEqual(alerts_4[0].chat_id, 1001)


if __name__ == "__main__":
    unittest.main()
