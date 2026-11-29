"""CLI entry point for running wildfire advisory/warning checks."""

import argparse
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


def format_report(
    criteria: AlertCriteria,
    observed_at: datetime,
    results: list[EvaluationResult],
) -> str:
    """Format station and zone-level evaluation results for CLI display."""
    jst_str = observed_at.astimezone(JST).strftime("%Y-%m-%d %H:%M JST")
    lines: list[str] = [
        f"=== 林野火災注意報・警報 判定レポート ({criteria.municipality_name}) ===",
        f"観測基準日時: {jst_str}",
        "",
        "【区域別 サマリー】",
    ]

    zone_levels: dict[str, AlertLevel] = {}
    for res in results:
        if res.zone_name not in zone_levels or (
            LEVEL_PRIORITY[res.level]
            > LEVEL_PRIORITY[zone_levels[res.zone_name]]
        ):
            zone_levels[res.zone_name] = res.level

    for zone_name, level in zone_levels.items():
        lines.append(f"  - {zone_name}: {LEVEL_LABELS[level]}")

    lines.append("")
    lines.append("【観測所別 詳細】")
    for res in results:
        reasons_str = " / ".join(res.reasons) if res.reasons else "-"
        lines.append(
            f"  [{res.zone_name}] {res.station_name}({res.station_id}): "
            f"{LEVEL_LABELS[res.level]} -> {reasons_str}"
        )

    lines.append("")
    lines.append("出典: 気象庁ホームページ（気象庁データを加工して作成）")

    return "\n".join(lines)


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

    print(format_report(criteria, observed_at, results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
