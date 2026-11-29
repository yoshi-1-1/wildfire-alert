"""Unit tests for wildfire alert evaluation logic and municipal presets."""

from datetime import datetime
from wildfire_alert.evaluator import (
    evaluate_wildfire_alert,
    get_nara_wide_area_criteria,
)
from wildfire_alert.models import (
    AlertCriteria,
    AlertLevel,
    MonthDay,
    WeatherObservation,
)


def _make_obs(
    observed_at: datetime = datetime(2026, 3, 15, 12, 0),
    precip_today_mm: float = 0.0,
    precip_3d_mm: float | None = 0.0,
    precip_30d_mm: float | None = 20.0,
    min_humidity_pct: float | None = 35.0,
    effective_humidity_pct: float | None = 55.0,
    max_wind_speed_ms: float | None = 5.0,
    is_dry_advisory: bool = False,
    is_gale_advisory: bool = False,
    has_snow_cover: bool = False,
) -> WeatherObservation:
    """Create a sample WeatherObservation with sensible defaults."""
    return WeatherObservation(
        zone_name="北部区域",
        station_id="64036",
        station_name="奈良",
        observed_at=observed_at,
        precip_today_mm=precip_today_mm,
        precip_3d_mm=precip_3d_mm,
        precip_30d_mm=precip_30d_mm,
        min_humidity_pct=min_humidity_pct,
        effective_humidity_pct=effective_humidity_pct,
        max_wind_speed_ms=max_wind_speed_ms,
        is_dry_advisory=is_dry_advisory,
        is_gale_advisory=is_gale_advisory,
        has_snow_cover=has_snow_cover,
    )


def test_season_boundaries_nara() -> None:
    """Verify Jan 1 and May 31 are active, while Jun 1 and Dec 31 are not."""
    criteria = get_nara_wide_area_criteria()

    jan_1 = evaluate_wildfire_alert(
        _make_obs(observed_at=datetime(2026, 1, 1, 9, 0)), criteria
    )
    may_31 = evaluate_wildfire_alert(
        _make_obs(observed_at=datetime(2026, 5, 31, 18, 0)), criteria
    )
    jun_1 = evaluate_wildfire_alert(
        _make_obs(observed_at=datetime(2026, 6, 1, 9, 0)), criteria
    )
    dec_31 = evaluate_wildfire_alert(
        _make_obs(observed_at=datetime(2026, 12, 31, 18, 0)), criteria
    )

    assert jan_1.level == AlertLevel.ADVISORY
    assert may_31.level == AlertLevel.ADVISORY
    assert jun_1.level == AlertLevel.NORMAL
    assert jun_1.reasons == ["発令対象期間外"]
    assert dec_31.level == AlertLevel.NORMAL


def test_precipitation_thresholds_boundary() -> None:
    """Verify exact threshold boundaries (3d <= 1.0mm and 30d <= 30.0mm)."""
    criteria = get_nara_wide_area_criteria()

    # 境界値ちょうど -> 注意報
    exact = evaluate_wildfire_alert(
        _make_obs(precip_3d_mm=1.0, precip_30d_mm=30.0), criteria
    )
    assert exact.level == AlertLevel.ADVISORY

    # 前3日が 0.1mm 超過 -> 該当なし
    over_3d = evaluate_wildfire_alert(
        _make_obs(precip_3d_mm=1.1, precip_30d_mm=30.0), criteria
    )
    assert over_3d.level == AlertLevel.NORMAL

    # 前30日が 0.1mm 超過 -> 該当なし
    over_30d = evaluate_wildfire_alert(
        _make_obs(precip_3d_mm=1.0, precip_30d_mm=30.1), criteria
    )
    assert over_30d.level == AlertLevel.NORMAL


def test_advisory_with_dry_advisory() -> None:
    """Verify 3d <= 1.0mm + dry advisory triggers ADVISORY even if 30d > 30."""
    criteria = get_nara_wide_area_criteria()

    res = evaluate_wildfire_alert(
        _make_obs(
            precip_3d_mm=0.5,
            precip_30d_mm=50.0,
            is_dry_advisory=True,
        ),
        criteria,
    )
    assert res.level == AlertLevel.ADVISORY
    assert any("乾燥注意報発表中" in r for r in res.reasons)


def test_warning_escalation_with_gale() -> None:
    """Verify gale advisory escalates ADVISORY to WARNING, but not NORMAL."""
    criteria = get_nara_wide_area_criteria()

    # 注意報条件 + 強風注意報 -> 警報
    warning_res = evaluate_wildfire_alert(
        _make_obs(
            precip_3d_mm=0.0,
            precip_30d_mm=10.0,
            is_gale_advisory=True,
        ),
        criteria,
    )
    assert warning_res.level == AlertLevel.WARNING
    assert "強風注意報発表中" in warning_res.reasons

    # 乾燥条件なし + 強風注意報のみ -> 発令なし
    gale_only = evaluate_wildfire_alert(
        _make_obs(
            precip_3d_mm=10.0,
            precip_30d_mm=50.0,
            is_gale_advisory=True,
        ),
        criteria,
    )
    assert gale_only.level == AlertLevel.NORMAL


def test_snow_cover_exclusion() -> None:
    """Verify snow cover suppresses alert issuance even when dry."""
    criteria = get_nara_wide_area_criteria()

    res = evaluate_wildfire_alert(
        _make_obs(
            precip_3d_mm=0.0,
            precip_30d_mm=5.0,
            is_dry_advisory=True,
            is_gale_advisory=True,
            has_snow_cover=True,
        ),
        criteria,
    )
    assert res.level == AlertLevel.NORMAL
    assert res.reasons == ["積雪が観測されているため除外"]


def test_custom_municipality_criteria() -> None:
    """Verify reusability with another municipality's humidity/wind rules."""
    custom_criteria = AlertCriteria(
        municipality_name="サンプル市消防本部",
        season_start=None,
        season_end=None,
        exclude_if_snow_cover=False,
        exclude_today_precip_min_mm=5.0,
        effective_humidity_max_pct=60.0,
        min_humidity_max_pct=40.0,
        warning_max_wind_speed_min_ms=10.0,
    )

    # 通年対象なので8月でも湿度条件 + 風速10.0m/s以上で警報
    warning_res = evaluate_wildfire_alert(
        _make_obs(
            observed_at=datetime(2026, 8, 10, 14, 0),
            effective_humidity_pct=60.0,
            min_humidity_pct=40.0,
            max_wind_speed_ms=10.0,
        ),
        custom_criteria,
    )
    assert warning_res.level == AlertLevel.WARNING

    # 当日降水量が 5.0mm に達したら解除
    cleared_res = evaluate_wildfire_alert(
        _make_obs(
            observed_at=datetime(2026, 8, 10, 15, 0),
            precip_today_mm=5.0,
            effective_humidity_pct=50.0,
            min_humidity_pct=30.0,
            max_wind_speed_ms=12.0,
        ),
        custom_criteria,
    )
    assert cleared_res.level == AlertLevel.NORMAL


def test_year_wrap_season() -> None:
    """Verify season spanning across year boundary (e.g., Nov 1 to Apr 30)."""
    wrap_criteria = AlertCriteria(
        municipality_name="冬期限定市",
        season_start=MonthDay(month=11, day=1),
        season_end=MonthDay(month=4, day=30),
        precip_3d_max_mm=1.0,
        precip_30d_max_mm=30.0,
    )

    dec_res = evaluate_wildfire_alert(
        _make_obs(observed_at=datetime(2026, 12, 15, 12, 0)), wrap_criteria
    )
    feb_res = evaluate_wildfire_alert(
        _make_obs(observed_at=datetime(2026, 2, 15, 12, 0)), wrap_criteria
    )
    jul_res = evaluate_wildfire_alert(
        _make_obs(observed_at=datetime(2026, 7, 15, 12, 0)), wrap_criteria
    )

    assert dec_res.level == AlertLevel.ADVISORY
    assert feb_res.level == AlertLevel.ADVISORY
    assert jul_res.level == AlertLevel.NORMAL
