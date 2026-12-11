"""Parser HTML thực tế của giavang.org cho giá vàng nhẫn."""

from __future__ import annotations

import json
import re
from datetime import datetime

from bs4 import BeautifulSoup, NavigableString, Tag

from src.models import GoldRingPrice, SourceConfig

_PRICE_PATTERN = re.compile(r"^\d+(?:[.,]\d{3})*$")
_TIMESTAMP_PATTERN = re.compile(r"(\d{2}:\d{2}:\d{2}\s+\d{2}/\d{2}/\d{4})")
_EMPTY_MARKERS = {"", "-", "--", "—", "n/a", "na"}


class ParseError(RuntimeError):
    """Lỗi khi HTML nguồn không đúng cấu trúc mong đợi."""


def _normalize_text(text: str) -> str:
    return " ".join(text.split()).strip()


def parse_price_value(raw_text: str | None) -> int | None:
    """Chuyển chuỗi giá dạng '132.500' (x1000đ/lượng) sang int 132500; '-' -> None."""
    if raw_text is None:
        return None
    cleaned = _normalize_text(raw_text).lower()
    if cleaned in _EMPTY_MARKERS:
        return None
    if not _PRICE_PATTERN.match(cleaned):
        raise ParseError(f"Định dạng giá không hợp lệ: '{raw_text}'")
    digits = cleaned.replace(".", "").replace(",", "")
    value = int(digits)
    if value <= 0:
        return None
    return value


def _extract_source_timestamp(soup: BeautifulSoup) -> str | None:
    headline = soup.select_one("h1.box-headline")
    if headline:
        small = headline.find("small")
        if small:
            match = _TIMESTAMP_PATTERN.search(_normalize_text(small.get_text(" ")))
            if match:
                return match.group(1)

    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw_json = script.string or script.get_text()
        if not raw_json:
            continue
        try:
            payload = json.loads(raw_json)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict) and payload.get("dateModified"):
            return str(payload["dateModified"])
    return None


def _extract_price_text_without_unit(price_tag: Tag) -> tuple[str, str]:
    """Lấy chuỗi số giá trong <span class='gold-price'>, bỏ qua <small class='gold-unit'>."""
    unit = "x1000đ/lượng"
    unit_tag = price_tag.find("small", class_="gold-unit")
    if unit_tag:
        unit_text = _normalize_text(unit_tag.get_text(" "))
        if unit_text:
            unit = unit_text

    parts: list[str] = []
    for child in price_tag.children:
        if isinstance(child, NavigableString):
            parts.append(str(child))
        elif isinstance(child, Tag) and child.name != "small":
            parts.append(child.get_text(" "))
    return _normalize_text(" ".join(parts)), unit


def _parse_gold_ring_from_price_box(
    soup: BeautifulSoup,
) -> tuple[bool, int | None, int | None, str]:
    """
    Đọc giá vàng nhẫn từ khối .gold-price-box:
    Tìm <h2> chứa 'Giá vàng Nhẫn', đọc <div class='row'> kế tiếp theo các
    <span class='gold-price-label'> ('Mua vào' / 'Bán ra').
    Trả về (found_ring_section, buy_price, sell_price, unit).
    """
    price_box = soup.select_one("div.gold-price-box")
    if price_box is None:
        return False, None, None, "x1000đ/lượng"

    ring_heading: Tag | None = None
    for heading in price_box.find_all("h2"):
        heading_text = _normalize_text(heading.get_text(" ")).lower()
        if "vàng nhẫn" in heading_text:
            ring_heading = heading
            break

    if ring_heading is None:
        return False, None, None, "x1000đ/lượng"

    buy_price: int | None = None
    sell_price: int | None = None
    unit = "x1000đ/lượng"

    for sibling in ring_heading.next_siblings:
        if not isinstance(sibling, Tag):
            continue
        if sibling.name == "h2":
            break

        labels = sibling.select("span.gold-price-label")
        for label_tag in labels:
            label_text = _normalize_text(label_tag.get_text(" ")).lower()
            container = label_tag.parent
            if container is None:
                continue
            price_tag = container.select_one("span.gold-price")
            if price_tag is None:
                continue
            raw_price, extracted_unit = _extract_price_text_without_unit(price_tag)
            unit = extracted_unit or unit

            if "mua vào" in label_text:
                buy_price = parse_price_value(raw_price)
            elif "bán ra" in label_text:
                sell_price = parse_price_value(raw_price)

    return True, buy_price, sell_price, unit


def _parse_gold_ring_from_table_fallback(
    soup: BeautifulSoup,
) -> tuple[bool, int | None, int | None]:
    """
    Fallback chỉ khi .gold-price-box không có mục 'Giá vàng Nhẫn':
    Chỉ lấy dòng có tên loại vàng chứa từ 'nhẫn' trong bảng chi tiết;
    nếu không có thì để trống (None), tuyệt đối không lấy vàng miếng hay loại khác.
    """
    table = soup.select_one("table.table")
    if table is None:
        return False, None, None

    headers = [
        _normalize_text(th.get_text(" ")).lower()
        for th in table.select("thead th")
    ]
    has_region_col = any("khu vực" in h for h in headers)

    tbody = table.find("tbody") or table
    for tr in tbody.find_all("tr"):
        cells = tr.find_all(["th", "td"], recursive=False)
        if not cells:
            continue
        # Bỏ qua dòng footer "Cập nhật lúc..."
        if any(cell.has_attr("colspan") for cell in cells):
            continue

        # Bảng có cột Khu vực (4 cột ở dòng đầu rowspan, 3 cột ở các dòng tiếp theo)
        if has_region_col and len(cells) >= 4:
            name_cell, buy_cell, sell_cell = cells[1], cells[2], cells[3]
        elif len(cells) >= 3:
            name_cell, buy_cell, sell_cell = cells[0], cells[1], cells[2]
        else:
            continue

        product_name = _normalize_text(name_cell.get_text(" ")).lower()
        if not product_name or "nhẫn" not in product_name:
            continue

        buy_price = parse_price_value(buy_cell.get_text(" "))
        sell_price = parse_price_value(sell_cell.get_text(" "))
        return True, buy_price, sell_price

    return False, None, None


def parse_gold_ring_html(
    html: str,
    source: SourceConfig,
    fetched_at: datetime,
) -> GoldRingPrice:
    """Phân tích HTML trang giavang.org và trích xuất duy nhất giá vàng nhẫn."""
    if not html or not html.strip():
        raise ParseError("Nội dung HTML rỗng.")

    soup = BeautifulSoup(html, "html.parser")
    has_box = soup.select_one("div.gold-price-box") is not None
    has_table = soup.select_one("table.table") is not None
    if not has_box and not has_table:
        raise ParseError("Không tìm thấy khối .gold-price-box hoặc bảng giá trên trang.")

    found_in_box, buy_price, sell_price, unit = _parse_gold_ring_from_price_box(soup)
    if not found_in_box:
        found_in_table, tbl_buy, tbl_sell = _parse_gold_ring_from_table_fallback(soup)
        if found_in_table:
            buy_price = tbl_buy
            sell_price = tbl_sell
        else:
            # Không có giá vàng nhẫn -> để trống theo yêu cầu, không lấy loại vàng khác
            buy_price = None
            sell_price = None

    return GoldRingPrice(
        brand=source.brand,
        brand_name=source.name,
        source_url=source.url,
        buy_price=buy_price,
        sell_price=sell_price,
        unit=unit,
        source_updated_at=_extract_source_timestamp(soup),
        fetched_at=fetched_at,
    )
