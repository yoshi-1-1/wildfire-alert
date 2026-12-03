"""CLI entry point for running wildfire advisory/warning checks."""

import argparse
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from urllib.error import URLError

from pydantic import ValidationError

from wildfire_alert.config import load_config
from wildfire_alert.evaluator import (
    evaluate_wildfire_alert,
    get_nara_wide_area_criteria,
)
from wildfire_alert.fetcher import (
    JST,
    PrecipitationHistoryStore,
    StationConfig,
    backfill_precipitation_history,
    build_observation_from_jma,
    fetch_amedas_map,
    fetch_latest_amedas_time,
    fetch_warning_json,
    get_nara_station_configs,
)
from wildfire_alert.models import AlertCriteria, AlertLevel, EvaluationResult
from wildfire_alert.notifier import (
    NotificationError,
    resolve_webhook_url,
    send_webhook,
)

LEVEL_PRIORITY: dict[AlertLevel, int] = {
    AlertLevel.NORMAL: 0,
    AlertLevel.ADVISORY: 1,
    AlertLevel.WARNING: 2,
}

LEVEL_LABELS: dict[AlertLevel, str] = {
    AlertLevel.NORMAL: "発令なし (NORMAL)",
    AlertLevel.ADVISORY: "林野火災注意報 (ADVISORY)",
    AlertLevel.WARNING: "林野火災警報 (WARNING)",
}


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        prog="wildfire-alert",
        description="気象庁アメダス・注意報データを用いた林野火災注意報・警報の判定ツール",
    )
    parser.add_argument(
        "-c",
        "--config",
        type=Path,
        default=None,
        help="自治体設定JSONファイルのパス（例: configs/nara.json）。省略時は奈良県広域消防組合デフォルト",
    )
    parser.add_argument(
        "--history",
        type=Path,
        default=Path("data/precip_history.json"),
        help="過去降水量キャッシュJSONの保存先パス（デフォルト: data/precip_history.json）",
    )
    parser.add_argument(
        "--webhook-url",
        default=None,
        help="通知先Webhook URL（未指定時は環境変数 WILDFIRE_WEBHOOK_URL を参照）",
    )
    parser.add_argument(
        "--notify-all",
        action="store_true",
        help="全区域が発令なし(NORMAL)の場合でも通知を送信する",
    )
    return parser.parse_args(argv)


def run_evaluation(
    criteria: AlertCriteria,
    stations: list[StationConfig],
    history_path: Path = Path("data/precip_history.json"),
) -> tuple[datetime, list[EvaluationResult]]:
    """Fetch JMA data, update 30-day history, and evaluate all stations."""
    observed_at = fetch_latest_amedas_time()
    amedas_map = fetch_amedas_map(observed_at)

    # 都道府県コード単位で重複なく注意報JSONを取得
    warning_cache: dict[str, dict[str, object]] = {}
    for st in stations:
        if st.prefecture_code not in warning_cache:
            warning_cache[st.prefecture_code] = fetch_warning_json(
                st.prefecture_code
            )

    store = PrecipitationHistoryStore(file_path=history_path)
    base_date = observed_at.astimezone(JST).date()

    results: list[EvaluationResult] = []
    for st in stations:
        backfill_precipitation_history(store, st, base_date, days=30)
        obs = build_observation_from_jma(
            config=st,
            observed_at=observed_at,
            amedas_map=amedas_map,
            warning_data=warning_cache[st.prefecture_code],
            store=store,
        )
        results.append(evaluate_wildfire_alert(obs, criteria))

    return observed_at, results


def summarize_zone_levels(
    results: list[EvaluationResult],
) -> dict[str, AlertLevel]:
    """Aggregate the highest alert level for each zone."""
    zone_levels: dict[str, AlertLevel] = {}
    for res in results:
        if res.zone_name not in zone_levels or (
            LEVEL_PRIORITY[res.level]
            > LEVEL_PRIORITY[zone_levels[res.zone_name]]
        ):
            zone_levels[res.zone_name] = res.level
    return zone_levels


def _format_precip_metric(
    actual: float | None,
    threshold: float | None,
) -> str:
    """Format observed precipitation value alongside its threshold."""
    actual_str = f"{actual:.1f}mm" if actual is not None else "欠測"
    if threshold is not None:
        return f"{actual_str}(基準<={threshold:.1f})"
    return actual_str


def _format_season_line(
    criteria: AlertCriteria,
    results: list[EvaluationResult],
) -> str:
    """Format configured active season and current in-season status."""
    if criteria.season_start is None or criteria.season_end is None:
        return "発令対象期間: 通年"

    period = (
        f"{criteria.season_start.month}/{criteria.season_start.day}〜"
        f"{criteria.season_end.month}/{criteria.season_end.day}"
    )
    if not results:
        return f"発令対象期間: {period}"
    status = "期間内" if results[0].is_in_season else "期間外"
    return f"発令対象期間: {period}（現在: {status}）"


def format_report(
    criteria: AlertCriteria,
    observed_at: datetime,
    results: list[EvaluationResult],
) -> str:
    """Format station and zone-level evaluation results for CLI and webhooks."""
    jst_str = observed_at.astimezone(JST).strftime("%Y-%m-%d %H:%M JST")
    lines: list[str] = [
        f"=== 林野火災注意報・警報 判定レポート ({criteria.municipality_name}) ===",
        f"観測基準日時: {jst_str}",
        _format_season_line(criteria, results),
        "",
        "【区域別 サマリー】",
    ]

    zone_levels = summarize_zone_levels(results)

    for zone_name, level in zone_levels.items():
        lines.append(f"- **{zone_name}**: {LEVEL_LABELS[level]}")

    lines.append("")
    lines.append("【観測所別 エビデンス詳細】")
    for res in results:
        p3_str = _format_precip_metric(res.precip_3d_mm, res.precip_3d_max_mm)
        p30_str = _format_precip_metric(
            res.precip_30d_mm, res.precip_30d_max_mm
        )
        dry_str = "発表中" if res.is_dry_advisory else "なし"
        gale_str = "発表中" if res.is_gale_advisory else "なし"
        snow_str = "あり" if res.has_snow_cover else "なし"
        reasons_str = " / ".join(res.reasons) if res.reasons else "-"

        lines.append("")
        lines.append(
            f"**[{res.zone_name}] {res.station_name} ({res.station_id})** : "
            f"{LEVEL_LABELS[res.level]}"
        )
        lines.append(
            f"- 降水量: 当日 {res.precip_today_mm:.1f}mm / "
            f"前3日 {p3_str} / 前30日 {p30_str}"
        )
        lines.append(
            f"- 注意報: 乾燥[{dry_str}] / 強風[{gale_str}] / 積雪[{snow_str}]"
        )
        lines.append(f"- 判定根拠: {reasons_str}")
        if res.reach_note:
            lines.append(f"- 警戒状況: {res.reach_note}")

    lines.append("")
    lines.append("出典: 気象庁ホームページ（気象庁データを加工して作成）")

    return "\n".join(lines)


def _notify_if_needed(
    criteria: AlertCriteria,
    results: list[EvaluationResult],
    report_text: str,
    cli_webhook_url: str | None,
    notify_all: bool,
) -> None:
    """Send webhook notification when alert criteria are met or forced."""
    webhook_url = resolve_webhook_url(cli_webhook_url)
    if not webhook_url:
        return

    zone_levels = summarize_zone_levels(results)
    has_alert = any(
        level != AlertLevel.NORMAL for level in zone_levels.values()
    )
    if not has_alert and not notify_all:
        return

    status_tag = "ALERT" if has_alert else "NORMAL"
    title = f"[Wildfire {status_tag}] {criteria.municipality_name}"
    try:
        send_webhook(webhook_url, title, report_text)
    except NotificationError as exc:
        print(f"[WARN] Webhook通知の送信に失敗しました: {exc}", file=sys.stderr)


def main(argv: Sequence[str] | None = None) -> int:
    """Execute wildfire alert evaluation from CLI options or default preset."""
    args = parse_args(argv)

    if args.config is not None:
        try:
            app_config = load_config(args.config)
        except OSError as exc:
            print(f"[ERROR] 設定ファイルの読み込みに失敗しました: {exc}")
            return 1
        except ValidationError as exc:
            print(f"[ERROR] 設定ファイルの形式が不正です:\n{exc}")
            return 1
        criteria = app_config.to_alert_criteria()
        stations = app_config.to_station_configs()
    else:
        criteria = get_nara_wide_area_criteria()
        stations = get_nara_station_configs()

    try:
        observed_at, results = run_evaluation(
            criteria, stations, history_path=args.history
        )
    except URLError as exc:
        print(f"[ERROR] 気象庁データの取得に失敗しました: {exc}")
        return 1

    report_text = format_report(criteria, observed_at, results)
    print(report_text)

    _notify_if_needed(
        criteria=criteria,
        results=results,
        report_text=report_text,
        cli_webhook_url=args.webhook_url,
        notify_all=args.notify_all,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
