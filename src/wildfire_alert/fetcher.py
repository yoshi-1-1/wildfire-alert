"""Fetcher, history store, and parser for JMA AMeDAS and warning JSONs."""

from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
import ssl
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import certifi
from pydantic import BaseModel, Field

from wildfire_alert.models import WeatherObservation

JST = timezone(timedelta(hours=9))
JMA_BOSAI_URL = "https://www.jma.go.jp/bosai"
JMA_PAST_URL = "https://www.data.jma.go.jp/stats/etrn/view/daily_a1.php"
USER_AGENT = (
    "wildfire-alert/0.1.0 (+https://github.com/yoshi-1-1/wildfire-alert)"
)

# 同一実行プロセス内の重複HTTPリクエストを防ぐメモリキャッシュ
_URL_CACHE: dict[str, str] = {}


class StationConfig(BaseModel):
    """Configuration mapping a municipal zone to JMA station/area codes."""

    zone_name: str
    station_id: str = Field(..., description="5-digit AMeDAS station ID")
    station_name: str
    prefecture_code: str = Field(..., description="6-digit JMA pref code")
    warning_area_code: str = Field(..., description="6-digit sub-area code")
    prec_no: str = Field(..., description="JMA past-data prefecture code")
    block_no: str = Field(..., description="JMA past-data station block code")


def get_nara_station_configs() -> list[StationConfig]:
    """Return representative JMA station mappings for Nara Wide-Area."""
    return [
        StationConfig(
            zone_name="北部区域",
            station_id="64036",
            station_name="奈良",
            prefecture_code="290000",
            warning_area_code="290010",
            prec_no="64",
            block_no="47780",
        ),
        StationConfig(
            zone_name="北部区域",
            station_id="64186",
            station_name="針",
            prefecture_code="290000",
            warning_area_code="290010",
            prec_no="64",
            block_no="0631",
        ),
        StationConfig(
            zone_name="北部区域",
            station_id="64251",
            station_name="大宇陀",
            prefecture_code="290000",
            warning_area_code="290010",
            prec_no="64",
            block_no="0633",
        ),
        StationConfig(
            zone_name="南部区域",
            station_id="64306",
            station_name="五條",
            prefecture_code="290000",
            warning_area_code="290020",
            prec_no="64",
            block_no="0635",
        ),
        StationConfig(
            zone_name="南部区域",
            station_id="64396",
            station_name="上北山",
            prefecture_code="290000",
            warning_area_code="290020",
            prec_no="64",
            block_no="1262",
        ),
        StationConfig(
            zone_name="南部区域",
            station_id="64416",
            station_name="風屋",
            prefecture_code="290000",
            warning_area_code="290020",
            prec_no="64",
            block_no="1228",
        ),
    ]


class PrecipitationHistoryStore:
    """Local JSON store accumulating daily precipitation per station."""

    def __init__(self, file_path: Path = Path("data/precip_history.json")) -> None:
        self.file_path = file_path
        self.data: dict[str, dict[str, float]] = self._load()

    def _load(self) -> dict[str, dict[str, float]]:
        if not self.file_path.exists():
            return {}
        raw = self.file_path.read_text(encoding="utf-8")
        loaded: dict[str, dict[str, float]] = json.loads(raw)
        return loaded

    def save(self) -> None:
        """Persist accumulated daily precipitation to disk."""
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(
            self.data, ensure_ascii=False, indent=2, sort_keys=True
        )
        self.file_path.write_text(serialized, encoding="utf-8")

    def update_daily(self, station_id: str, target_date: date, mm: float) -> None:
        """Upsert a single day's precipitation value."""
        station_records = self.data.setdefault(station_id, {})
        station_records[target_date.isoformat()] = round(mm, 1)

    def missing_dates(
        self, station_id: str, base_date: date, days: int = 30
    ) -> list[date]:
        """Return dates in [base_date - days, base_date - 1] lacking records."""
        station_records = self.data.get(station_id, {})
        missing: list[date] = []
        for offset in range(1, days + 1):
            d = base_date - timedelta(days=offset)
            if d.isoformat() not in station_records:
                missing.append(d)
        return missing

    def sum_previous_days(
        self, station_id: str, base_date: date, days: int
    ) -> float | None:
        """Sum precipitation for the preceding `days` before `base_date`."""
        if self.missing_dates(station_id, base_date, days):
            return None
        station_records = self.data[station_id]
        total = 0.0
        for offset in range(1, days + 1):
            d = base_date - timedelta(days=offset)
            total += station_records[d.isoformat()]
        return round(total, 1)


def clear_url_cache() -> None:
    """Clear in-memory HTTP response cache."""
    _URL_CACHE.clear()


def _fetch_text(
    url: str,
    timeout: float = 10.0,
    max_retries: int = 3,
    use_cache: bool = True,
) -> str:
    """Fetch raw UTF-8 text with User-Agent, in-memory cache, and retries."""
    if use_cache and url in _URL_CACHE:
        return _URL_CACHE[url]

    req = Request(url, headers={"User-Agent": USER_AGENT})
    context = ssl.create_default_context(cafile=certifi.where())

    last_exc: Exception | None = None
    for attempt in range(max_retries):
        try:
            with urlopen(req, timeout=timeout, context=context) as resp:
                raw_bytes: bytes = resp.read()
                text = raw_bytes.decode("utf-8")
                if use_cache:
                    _URL_CACHE[url] = text
                return text
        except HTTPError as exc:
            last_exc = exc
            if exc.code not in (429, 500, 502, 503, 504):
                raise
        except URLError as exc:
            last_exc = exc

        if attempt < max_retries - 1:
            time.sleep(1.5 * (attempt + 1))

    assert last_exc is not None
    raise last_exc


def fetch_latest_amedas_time() -> datetime:
    """Fetch the latest available AMeDAS observation timestamp."""
    url = f"{JMA_BOSAI_URL}/amedas/data/latest_time.txt"
    raw = _fetch_text(url, use_cache=False).strip()
    return datetime.fromisoformat(raw)


def fetch_amedas_map(target_time: datetime) -> dict[str, Any]:
    """Fetch nationwide AMeDAS observation map JSON for a given hour."""
    ts = target_time.astimezone(JST).strftime("%Y%m%d%H0000")
    url = f"{JMA_BOSAI_URL}/amedas/data/map/{ts}.json"
    raw = _fetch_text(url)
    parsed: dict[str, Any] = json.loads(raw)
    return parsed


def fetch_warning_json(prefecture_code: str) -> dict[str, Any]:
    """Fetch JMA active advisories/warnings JSON for a prefecture."""
    url = f"{JMA_BOSAI_URL}/warning/data/warning/{prefecture_code}.json"
    raw = _fetch_text(url)
    parsed: dict[str, Any] = json.loads(raw)
    return parsed


def _extract_jma_value(entry: dict[str, Any], key: str) -> float | None:
    """Extract a valid numeric value from JMA [value, quality] array."""
    raw = entry.get(key)
    if not isinstance(raw, list) or len(raw) < 2:
        return None
    val, quality = raw[0], raw[1]
    if val is None or quality != 0:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    return None


def parse_jma_daily_html(html: str, is_kansho: bool = False) -> dict[int, float]:
    """Parse day -> daily precipitation (mm) from JMA daily_a1/s1 HTML."""
    results: dict[int, float] = {}
    row_pattern = re.compile(r"<tr[^>]*>(.*?)</tr>", re.DOTALL)
    cell_pattern = re.compile(r"<td[^>]*>(.*?)</td>", re.DOTALL)
    tag_strip = re.compile(r"<[^>]+>")
    precip_col = 3 if is_kansho else 1

    for row_match in row_pattern.finditer(html):
        cells = [
            tag_strip.sub("", c).strip()
            for c in cell_pattern.findall(row_match.group(1))
        ]
        if len(cells) <= precip_col or not cells[0].isdigit():
            continue
        day = int(cells[0])
        precip_str = (
            cells[precip_col]
            .replace(")", "")
            .replace("]", "")
            .replace("#", "")
            .replace("*", "")
            .strip()
        )
        if precip_str in ("--", "", "×", "///"):
            results[day] = 0.0
        else:
            try:
                results[day] = float(precip_str)
            except ValueError:
                continue
    return results


def backfill_precipitation_history(
    store: PrecipitationHistoryStore,
    config: StationConfig,
    base_date: date,
    days: int = 30,
) -> None:
    """Backfill missing daily precipitation from JMA historical tables."""
    missing = store.missing_dates(config.station_id, base_date, days)
    if not missing:
        return

    year_months = sorted({(d.year, d.month) for d in missing})
    for year, month in year_months:
        # 官署（ブロック番号5桁: 例47780）は daily_s1.php、アメダス（4桁）は daily_a1.php
        is_kansho = len(config.block_no) == 5
        endpoint = (
            "https://www.data.jma.go.jp/stats/etrn/view/daily_s1.php"
            if is_kansho
            else JMA_PAST_URL
        )
        url = (
            f"{endpoint}?prec_no={config.prec_no}"
            f"&block_no={config.block_no}&year={year}&month={month}&day=&view="
        )
        was_cached = url in _URL_CACHE
        html = _fetch_text(url)
        daily_map = parse_jma_daily_html(html, is_kansho=is_kansho)
        for day_num, mm in daily_map.items():
            try:
                target_d = date(year, month, day_num)
            except ValueError:
                continue
            if target_d < base_date:
                store.update_daily(config.station_id, target_d, mm)
        if not was_cached:
            time.sleep(1.0)

    store.save()


def parse_active_advisories(
    warning_data: dict[str, Any],
    warning_area_code: str,
) -> tuple[bool, bool]:
    """Parse (is_dry_advisory, is_gale_advisory) for a sub-area code."""
    is_dry = False
    is_gale = False

    area_types = warning_data.get("areaTypes", [])
    if not isinstance(area_types, list):
        return (False, False)

    for area_type in area_types:
        if not isinstance(area_type, dict):
            continue
        areas = area_type.get("areas", [])
        if not isinstance(areas, list):
            continue
        for area in areas:
            if not isinstance(area, dict):
                continue
            if area.get("code") != warning_area_code:
                continue
            warnings = area.get("warnings", [])
            if not isinstance(warnings, list):
                continue
            for item in warnings:
                if not isinstance(item, dict):
                    continue
                status = item.get("status")
                code = item.get("code")
                if status in ("発表", "継続"):
                    if code == "13":
                        is_dry = True
                    elif code in ("05", "02"):
                        is_gale = True

    return (is_dry, is_gale)


def build_observation_from_jma(
    config: StationConfig,
    observed_at: datetime,
    amedas_map: dict[str, Any],
    warning_data: dict[str, Any],
    store: PrecipitationHistoryStore,
) -> WeatherObservation:
    """Build a WeatherObservation using live JMA data and 3d/30d history."""
    station_raw = amedas_map.get(config.station_id, {})
    if not isinstance(station_raw, dict):
        station_raw = {}

    precip_24h = _extract_jma_value(station_raw, "precipitation24h")
    humidity = _extract_jma_value(station_raw, "humidity")
    wind = _extract_jma_value(station_raw, "wind")
    snow = _extract_jma_value(station_raw, "snow")

    base_date = observed_at.astimezone(JST).date()
    precip_3d = store.sum_previous_days(config.station_id, base_date, days=3)
    precip_30d = store.sum_previous_days(config.station_id, base_date, days=30)

    is_dry, is_gale = parse_active_advisories(
        warning_data, config.warning_area_code
    )

    return WeatherObservation(
        zone_name=config.zone_name,
        station_id=config.station_id,
        station_name=config.station_name,
        observed_at=observed_at,
        precip_today_mm=precip_24h if precip_24h is not None else 0.0,
        precip_3d_mm=precip_3d,
        precip_30d_mm=precip_30d,
        min_humidity_pct=humidity,
        max_wind_speed_ms=wind,
        is_dry_advisory=is_dry,
        is_gale_advisory=is_gale,
        has_snow_cover=(snow is not None and snow > 0.0),
    )
