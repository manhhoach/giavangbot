"""HTTP crawler bất đồng bộ cho các nguồn giá vàng nhẫn."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone, timedelta

import httpx

from src.crawler.parser import ParseError, parse_gold_ring_html
from src.models import BrandId, CrawlResult, SourceConfig

logger = logging.getLogger(__name__)

VN_TZ = timezone(timedelta(hours=7))

_DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
}


class PriceCrawler:
    """Quản lý việc crawl song song và xử lý lỗi độc lập cho từng thương hiệu."""

    def __init__(
        self,
        sources: dict[BrandId, SourceConfig],
        timeout_seconds: float = 15.0,
    ) -> None:
        self._sources = sources
        self._timeout_seconds = timeout_seconds

    async def fetch_source(
        self,
        client: httpx.AsyncClient,
        source: SourceConfig,
    ) -> CrawlResult:
        """Crawl và parse một nguồn duy nhất, tự cô lập lỗi nội bộ."""
        now = datetime.now(VN_TZ)
        try:
            response = await client.get(source.url)
            response.raise_for_status()
            price = parse_gold_ring_html(response.text, source=source, fetched_at=now)
            return CrawlResult(
                brand=source.brand,
                brand_name=source.name,
                ok=True,
                price=price,
                error=None,
                fetched_at=now,
            )
        except httpx.TimeoutException as exc:
            err = f"Timeout sau {self._timeout_seconds:.0f}s ({type(exc).__name__})"
            logger.warning("[%s] %s", source.brand.value, err)
            return CrawlResult(
                brand=source.brand,
                brand_name=source.name,
                ok=False,
                error=err,
                fetched_at=now,
            )
        except httpx.HTTPStatusError as exc:
            err = f"HTTP {exc.response.status_code} khi tải {source.url}"
            logger.warning("[%s] %s", source.brand.value, err)
            return CrawlResult(
                brand=source.brand,
                brand_name=source.name,
                ok=False,
                error=err,
                fetched_at=now,
            )
        except httpx.HTTPError as exc:
            err = f"Lỗi kết nối HTTP: {exc}"
            logger.warning("[%s] %s", source.brand.value, err)
            return CrawlResult(
                brand=source.brand,
                brand_name=source.name,
                ok=False,
                error=err,
                fetched_at=now,
            )
        except ParseError as exc:
            err = f"Lỗi phân tích HTML: {exc}"
            logger.warning("[%s] %s", source.brand.value, err)
            return CrawlResult(
                brand=source.brand,
                brand_name=source.name,
                ok=False,
                error=err,
                fetched_at=now,
            )
        except Exception as exc:  # pragma: no cover - lớp bảo vệ cuối
            err = f"Lỗi không xác định: {type(exc).__name__}: {exc}"
            logger.exception("[%s] %s", source.brand.value, err)
            return CrawlResult(
                brand=source.brand,
                brand_name=source.name,
                ok=False,
                error=err,
                fetched_at=now,
            )

    async def fetch_all(self) -> dict[BrandId, CrawlResult]:
        """Crawl tất cả nguồn song song; lỗi của 1 nguồn không ảnh hưởng nguồn khác."""
        timeout = httpx.Timeout(self._timeout_seconds)
        async with httpx.AsyncClient(
            timeout=timeout,
            headers=_DEFAULT_HEADERS,
            follow_redirects=True,
        ) as client:
            tasks = [
                self.fetch_source(client, source)
                for source in self._sources.values()
            ]
            results = await asyncio.gather(*tasks, return_exceptions=True)

        mapped: dict[BrandId, CrawlResult] = {}
        for source, item in zip(self._sources.values(), results, strict=True):
            if isinstance(item, BaseException):
                now = datetime.now(VN_TZ)
                err = f"Lỗi task bất ngờ: {type(item).__name__}: {item}"
                logger.exception("[%s] %s", source.brand.value, err)
                mapped[source.brand] = CrawlResult(
                    brand=source.brand,
                    brand_name=source.name,
                    ok=False,
                    error=err,
                    fetched_at=now,
                )
            else:
                mapped[source.brand] = item
        return mapped
