"""Core evaluation engine for municipal wildfire advisories and warnings."""

from datetime import datetime
from wildfire_alert.models import (
    AlertCriteria,
    AlertLevel,
    EvaluationResult,
    MonthDay,
    WeatherObservation,
)


def get_nara_wide_area_criteria() -> AlertCriteria:
    """Return preset alert criteria for Nara Wide-Area Fire Association."""
    return AlertCriteria(
        municipality_name="奈良県広域消防組合",
        season_start=MonthDay(month=1, day=1),
        season_end=MonthDay(month=5, day=31),
        exclude_if_snow_cover=True,
        exclude_today_precip_min_mm=None,
        precip_3d_max_mm=1.0,
        precip_30d_max_mm=30.0,
        advisory_requires_dry_advisory=True,
        effective_humidity_max_pct=None,
        min_humidity_max_pct=None,
        warning_requires_gale_advisory=True,
        warning_max_wind_speed_min_ms=None,
    )


def _is_in_season(
    observed_at: datetime,
    start: MonthDay | None,
    end: MonthDay | None,
) -> bool:
    """Check whether observed_at falls within the configured active season."""
    if start is None or end is None:
        return True

    current = (observed_at.month, observed_at.day)
    start_md = start.to_tuple()
    end_md = end.to_tuple()

    if start_md <= end_md:
        return start_md <= current <= end_md
    # 年をまたぐ期間設定（例：11月1日〜翌年4月30日）への対応
    return current >= start_md or current <= end_md


def _check_exclusions(
    obs: WeatherObservation,
    criteria: AlertCriteria,
) -> str | None:
    """Return an exclusion reason if alert issuance should be suppressed."""
    if criteria.exclude_if_snow_cover and obs.has_snow_cover:
        return "積雪が観測されているため除外"

    if (
        criteria.exclude_today_precip_min_mm is not None
        and obs.precip_today_mm >= criteria.exclude_today_precip_min_mm
    ):
        return (
            f"当日降水量({obs.precip_today_mm:.1f}mm)が"
            f"解除基準({criteria.exclude_today_precip_min_mm:.1f}mm)以上"
        )

    return None


def _evaluate_advisory_reasons(
    obs: WeatherObservation,
    criteria: AlertCriteria,
) -> list[str]:
    """Return a list of matched advisory conditions."""
    reasons: list[str] = []

    # 条件A: 前3日降水量 <= X かつ 前30日降水量 <= Y
    if (
        criteria.precip_3d_max_mm is not None
        and criteria.precip_30d_max_mm is not None
        and obs.precip_3d_mm is not None
        and obs.precip_30d_mm is not None
    ):
        if (
            obs.precip_3d_mm <= criteria.precip_3d_max_mm
            and obs.precip_30d_mm <= criteria.precip_30d_max_mm
        ):
            reasons.append(
                f"前3日降水量({obs.precip_3d_mm:.1f}mm <= "
                f"{criteria.precip_3d_max_mm:.1f}mm) かつ "
                f"前30日降水量({obs.precip_30d_mm:.1f}mm <= "
                f"{criteria.precip_30d_max_mm:.1f}mm)"
            )

    # 条件B: 前3日降水量 <= X かつ 乾燥注意報発表中
    if (
        criteria.advisory_requires_dry_advisory
        and criteria.precip_3d_max_mm is not None
        and obs.precip_3d_mm is not None
    ):
        if (
            obs.precip_3d_mm <= criteria.precip_3d_max_mm
            and obs.is_dry_advisory
        ):
            reasons.append(
                f"前3日降水量({obs.precip_3d_mm:.1f}mm <= "
                f"{criteria.precip_3d_max_mm:.1f}mm) かつ 乾燥注意報発表中"
            )

    # 条件C: 実効湿度 <= X かつ 最小湿度 <= Y（他市町村向け汎用ルール）
    if (
        criteria.effective_humidity_max_pct is not None
        and criteria.min_humidity_max_pct is not None
        and obs.effective_humidity_pct is not None
        and obs.min_humidity_pct is not None
    ):
        if (
            obs.effective_humidity_pct <= criteria.effective_humidity_max_pct
            and obs.min_humidity_pct <= criteria.min_humidity_max_pct
        ):
            reasons.append(
                f"実効湿度({obs.effective_humidity_pct:.1f}% <= "
                f"{criteria.effective_humidity_max_pct:.1f}%) かつ "
                f"最小湿度({obs.min_humidity_pct:.1f}% <= "
                f"{criteria.min_humidity_max_pct:.1f}%)"
            )

    return reasons


def _evaluate_warning_reasons(
    obs: WeatherObservation,
    criteria: AlertCriteria,
) -> list[str]:
    """Return a list of matched warning escalation conditions."""
    reasons: list[str] = []

    if criteria.warning_requires_gale_advisory and obs.is_gale_advisory:
        reasons.append("強風注意報発表中")

    if (
        criteria.warning_max_wind_speed_min_ms is not None
        and obs.max_wind_speed_ms is not None
    ):
        if obs.max_wind_speed_ms >= criteria.warning_max_wind_speed_min_ms:
            reasons.append(
                f"最大風速({obs.max_wind_speed_ms:.1f}m/s >= "
                f"{criteria.warning_max_wind_speed_min_ms:.1f}m/s)"
            )

    return reasons


def _build_reach_note(
    obs: WeatherObservation,
    criteria: AlertCriteria,
    level: AlertLevel,
    in_season: bool,
    advisory_reasons: list[str],
) -> str | None:
    """Build an operational 'reach' note showing proximity to alert thresholds."""
    if not in_season:
        if advisory_reasons:
            return "期間外（※気象条件は注意報基準に到達）"
        return None

    if level == AlertLevel.ADVISORY:
        if criteria.warning_requires_gale_advisory and not obs.is_gale_advisory:
            return "警報リーチ（強風注意報の発表で警報へ移行）"
        return None

    if level == AlertLevel.NORMAL:
        if (
            criteria.precip_3d_max_mm is not None
            and obs.precip_3d_mm is not None
            and obs.precip_3d_mm <= criteria.precip_3d_max_mm
        ):
            hints: list[str] = []
            if (
                criteria.precip_30d_max_mm is not None
                and obs.precip_30d_mm is not None
            ):
                diff_30d = obs.precip_30d_mm - criteria.precip_30d_max_mm
                if 0 < diff_30d <= 10.0:
                    hints.append(f"前30日降水量あと-{diff_30d:.1f}mm")
            if (
                criteria.advisory_requires_dry_advisory
                and not obs.is_dry_advisory
            ):
                hints.append("乾燥注意報の発表")
            if hints:
                return f"注意報リーチ（前3日条件達成／{' または '.join(hints)}で発令）"

    return None


def _make_result(
    obs: WeatherObservation,
    criteria: AlertCriteria,
    level: AlertLevel,
    reasons: list[str],
    in_season: bool,
    reach_note: str | None = None,
) -> EvaluationResult:
    """Construct EvaluationResult populated with observed evidence metrics."""
    return EvaluationResult(
        municipality_name=criteria.municipality_name,
        zone_name=obs.zone_name,
        station_id=obs.station_id,
        station_name=obs.station_name,
        evaluated_at=obs.observed_at,
        level=level,
        reasons=reasons,
        precip_today_mm=obs.precip_today_mm,
        precip_3d_mm=obs.precip_3d_mm,
        precip_30d_mm=obs.precip_30d_mm,
        precip_3d_max_mm=criteria.precip_3d_max_mm,
        precip_30d_max_mm=criteria.precip_30d_max_mm,
        is_dry_advisory=obs.is_dry_advisory,
        is_gale_advisory=obs.is_gale_advisory,
        has_snow_cover=obs.has_snow_cover,
        is_in_season=in_season,
        reach_note=reach_note,
    )


def evaluate_wildfire_alert(
    obs: WeatherObservation,
    criteria: AlertCriteria,
) -> EvaluationResult:
    """Evaluate a weather observation against municipal alert criteria."""
    in_season = _is_in_season(
        obs.observed_at, criteria.season_start, criteria.season_end
    )
    advisory_reasons = _evaluate_advisory_reasons(obs, criteria)

    # 1. 発令期間チェック
    if not in_season:
        reach_note = _build_reach_note(
            obs, criteria, AlertLevel.NORMAL, in_season, advisory_reasons
        )
        return _make_result(
            obs,
            criteria,
            AlertLevel.NORMAL,
            ["発令対象期間外"],
            in_season,
            reach_note,
        )

    # 2. 除外・解除条件チェック
    exclusion_reason = _check_exclusions(obs, criteria)
    if exclusion_reason is not None:
        return _make_result(
            obs,
            criteria,
            AlertLevel.NORMAL,
            [exclusion_reason],
            in_season,
        )

    # 3. 注意報条件チェック
    if not advisory_reasons:
        reach_note = _build_reach_note(
            obs, criteria, AlertLevel.NORMAL, in_season, advisory_reasons
        )
        return _make_result(
            obs,
            criteria,
            AlertLevel.NORMAL,
            ["発令基準に該当なし"],
            in_season,
            reach_note,
        )

    # 4. 警報への引き上げチェック
    warning_reasons = _evaluate_warning_reasons(obs, criteria)
    if warning_reasons:
        return _make_result(
            obs,
            criteria,
            AlertLevel.WARNING,
            advisory_reasons + warning_reasons,
            in_season,
        )

    reach_note = _build_reach_note(
        obs, criteria, AlertLevel.ADVISORY, in_season, advisory_reasons
    )
    return _make_result(
        obs,
        criteria,
        AlertLevel.ADVISORY,
        advisory_reasons,
        in_season,
        reach_note,
    )
