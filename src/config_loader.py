"""Nạp và kiểm tra hợp lệ cấu hình từ .env và file JSON mặc định."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from src.models import AppConfig, BrandId, PriceType, SourceConfig, ThresholdPair


class ConfigError(RuntimeError):
    """Lỗi cấu hình hệ thống."""


def _parse_optional_int(value: Any, field_name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"Trường '{field_name}' phải là số nguyên hoặc null.")
    if value <= 0:
        raise ConfigError(f"Trường '{field_name}' phải lớn hơn 0 (nhận {value}).")
    return value


def _parse_allowed_chat_ids(raw: str) -> frozenset[int]:
    if not raw.strip():
        return frozenset()
    result: set[int] = set()
    for part in raw.split(","):
        token = part.strip()
        if not token:
            continue
        try:
            result.add(int(token))
        except ValueError as exc:
            raise ConfigError(f"ALLOWED_CHAT_IDS chứa chat_id không hợp lệ: '{token}'.") from exc
    return frozenset(result)


def load_app_config(base_dir: Path | None = None) -> AppConfig:
    """Đọc biến môi trường (.env) và file cấu hình mặc định."""
    root = base_dir or Path(__file__).resolve().parent.parent
    load_dotenv(root / ".env")

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise ConfigError("Thiếu TELEGRAM_BOT_TOKEN trong biến môi trường hoặc file .env.")

    raw_config_path = os.getenv("CONFIG_PATH", "config/default_config.json").strip()
    config_path = Path(raw_config_path)
    if not config_path.is_absolute():
        config_path = root / config_path

    if not config_path.is_file():
        raise ConfigError(f"Không tìm thấy file cấu hình mặc định: {config_path}")

    try:
        raw_data = json.loads(config_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"File cấu hình JSON không hợp lệ ({config_path}): {exc}") from exc

    if not isinstance(raw_data, dict):
        raise ConfigError("Cấu hình JSON gốc phải là một object.")

    crawl_interval = int(raw_data.get("crawl_interval_seconds", 60))
    if crawl_interval < 10:
        raise ConfigError("crawl_interval_seconds phải >= 10 giây.")

    request_timeout = float(raw_data.get("request_timeout_seconds", 15))
    if request_timeout <= 0:
        raise ConfigError("request_timeout_seconds phải > 0.")

    hysteresis = int(raw_data.get("hysteresis", 0))
    if hysteresis < 0:
        raise ConfigError("hysteresis phải >= 0.")

    raw_sources = raw_data.get("sources")
    if not isinstance(raw_sources, dict):
        raise ConfigError("Thiếu hoặc sai định dạng mục 'sources' trong config.")

    sources: dict[BrandId, SourceConfig] = {}
    for brand in BrandId:
        entry = raw_sources.get(brand.value)
        if not isinstance(entry, dict):
            raise ConfigError(f"Thiếu cấu hình nguồn '{brand.value}' trong 'sources'.")
        name = str(entry.get("name", "")).strip()
        url = str(entry.get("url", "")).strip()
        if not name or not url:
            raise ConfigError(f"Nguồn '{brand.value}' thiếu 'name' hoặc 'url'.")
        sources[brand] = SourceConfig(brand=brand, name=name, url=url)

    raw_thresholds = raw_data.get("default_thresholds")
    if not isinstance(raw_thresholds, dict):
        raise ConfigError("Thiếu hoặc sai định dạng mục 'default_thresholds' trong config.")

    default_thresholds: dict[BrandId, dict[PriceType, ThresholdPair]] = {}
    for brand in BrandId:
        brand_cfg = raw_thresholds.get(brand.value, {})
        if not isinstance(brand_cfg, dict):
            raise ConfigError(f"default_thresholds.{brand.value} phải là object.")
        brand_pairs: dict[PriceType, ThresholdPair] = {}
        for ptype in PriceType:
            pair_cfg = brand_cfg.get(ptype.value, {})
            if not isinstance(pair_cfg, dict):
                raise ConfigError(
                    f"default_thresholds.{brand.value}.{ptype.value} phải là object."
                )
            min_p = _parse_optional_int(
                pair_cfg.get("min"), f"default_thresholds.{brand.value}.{ptype.value}.min"
            )
            max_p = _parse_optional_int(
                pair_cfg.get("max"), f"default_thresholds.{brand.value}.{ptype.value}.max"
            )
            if min_p is not None and max_p is not None and min_p >= max_p:
                raise ConfigError(
                    f"default_thresholds.{brand.value}.{ptype.value}: min ({min_p}) phải nhỏ hơn max ({max_p})."
                )
            brand_pairs[ptype] = ThresholdPair(min_price=min_p, max_price=max_p)
        default_thresholds[brand] = brand_pairs

    return AppConfig(
        telegram_bot_token=token,
        config_path=str(config_path),
        log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO",
        allowed_chat_ids=_parse_allowed_chat_ids(os.getenv("ALLOWED_CHAT_IDS", "")),
        crawl_interval_seconds=crawl_interval,
        request_timeout_seconds=request_timeout,
        hysteresis=hysteresis,
        sources=sources,
        default_thresholds=default_thresholds,
    )
