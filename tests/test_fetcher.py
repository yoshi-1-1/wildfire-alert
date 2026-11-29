"""Unit tests for JMA JSON/HTML parsers and precipitation history store."""

from datetime import date, datetime, timedelta
from pathlib import Path
from wildfire_alert.fetcher import (
    JST,
    PrecipitationHistoryStore,
    StationConfig,
    build_observation_from_jma,
    parse_active_advisories,
    parse_jma_daily_html,
)


def _sample_station() -> StationConfig:
    return StationConfig(
        zone_name="北部区域",
        station_id="64036",
        station_name="奈良",
        prefecture_code="290000",
        warning_area_code="290010",
        prec_no="64",
        block_no="47780",
    )


def test_precipitation_history_store_sums(tmp_path: Path) -> None:
    """Verify 3-day and 30-day rolling sums exclude the base_date itself."""
    history_file = tmp_path / "precip_history.json"
    store = PrecipitationHistoryStore(file_path=history_file)

    base_date = date(2026, 3, 31)
    # 3月1日〜3月30日（前30日間）に毎日 1.0mm を記録
    for offset in range(1, 31):
        d = base_date - timedelta(days=offset)
        store.update_daily("64036", d, 1.0)
    # 当日（3月31日）に 50.0mm があっても前3日・前30日合計には含めない
    store.update_daily("64036", base_date, 50.0)
    store.save()

    reloaded = PrecipitationHistoryStore(file_path=history_file)
    assert reloaded.missing_dates("64036", base_date, days=30) == []
    assert reloaded.sum_previous_days("64036", base_date, days=3) == 3.0
    assert reloaded.sum_previous_days("64036", base_date, days=30) == 30.0


def test_precipitation_history_missing_returns_none(tmp_path: Path) -> None:
    """Verify sum_previous_days returns None when any day is missing."""
    store = PrecipitationHistoryStore(file_path=tmp_path / "empty.json")
    base_date = date(2026, 3, 31)
    store.update_daily("64036", date(2026, 3, 30), 0.0)

    assert store.sum_previous_days("64036", base_date, days=3) is None


def test_parse_jma_daily_html() -> None:
    """Verify HTML table extraction handles kansho and amedas columns."""
    kansho_html = """
    <table>
      <tr><td>1</td><td>1010</td><td>1015</td><td>0.0</td></tr>
      <tr><td>2</td><td>1012</td><td>1016</td><td>--</td></tr>
      <tr><td>3</td><td>1008</td><td>1012</td><td>12.5)</td></tr>
      <tr><td>4</td><td>1009</td><td>1013</td><td>×</td></tr>
    </table>
    """
    assert parse_jma_daily_html(kansho_html, is_kansho=True) == {
        1: 0.0,
        2: 0.0,
        3: 12.5,
        4: 0.0,
    }

    amedas_html = """
    <table>
      <tr><td>1</td><td>0.0</td><td>15.2</td></tr>
      <tr><td>2</td><td>--</td><td>14.8</td></tr>
      <tr><td>3</td><td>8.5]</td><td>13.0</td></tr>
      <tr><td>4</td><td>///</td><td>12.1</td></tr>
    </table>
    """
    assert parse_jma_daily_html(amedas_html, is_kansho=False) == {
        1: 0.0,
        2: 0.0,
        3: 8.5,
        4: 0.0,
    }


def test_parse_active_advisories() -> None:
    """Verify extraction of dry (13) and gale (05) advisories by area code."""
    warning_payload = {
        "areaTypes": [
            {
                "areas": [
                    {
                        "code": "290010",
                        "warnings": [
                            {"code": "13", "status": "発表"},
                            {"code": "05", "status": "解除"},
                        ],
                    },
                    {
                        "code": "290020",
                        "warnings": [
                            {"code": "13", "status": "継続"},
                            {"code": "05", "status": "発表"},
                        ],
                    },
                ]
            }
        ]
    }

    assert parse_active_advisories(warning_payload, "290010") == (True, False)
    assert parse_active_advisories(warning_payload, "290020") == (True, True)


def test_build_observation_from_jma(tmp_path: Path) -> None:
    """Verify WeatherObservation assembly with quality filtering and history."""
    station = _sample_station()
    store = PrecipitationHistoryStore(file_path=tmp_path / "hist.json")
    base_date = date(2026, 4, 10)
    for offset in range(1, 31):
        store.update_daily("64036", base_date - timedelta(days=offset), 0.0)

    amedas_map = {
        "64036": {
            "precipitation24h": [0.0, 0],
            "humidity": [32, 0],
            "wind": [11.5, 0],
            "snow": [0, 0],
        }
    }
    warning_data = {
        "areaTypes": [
            {
                "areas": [
                    {
                        "code": "290010",
                        "warnings": [
                            {"code": "13", "status": "継続"},
                            {"code": "05", "status": "発表"},
                        ],
                    }
                ]
            }
        ]
    }

    obs = build_observation_from_jma(
        config=station,
        observed_at=datetime(2026, 4, 10, 14, 0, tzinfo=JST),
        amedas_map=amedas_map,
        warning_data=warning_data,
        store=store,
    )

    assert obs.precip_3d_mm == 0.0
    assert obs.precip_30d_mm == 0.0
    assert obs.min_humidity_pct == 32.0
    assert obs.max_wind_speed_ms == 11.5
    assert obs.is_dry_advisory is True
    assert obs.is_gale_advisory is True
    assert obs.has_snow_cover is False
