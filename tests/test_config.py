"""Unit tests for external JSON configuration loading and CLI --config option."""

from datetime import datetime
import json
from pathlib import Path

from pydantic import ValidationError
import pytest

from wildfire_alert import main as main_module
from wildfire_alert.config import load_config
from wildfire_alert.fetcher import JST
from wildfire_alert.models import AlertLevel, EvaluationResult


def test_load_nara_config() -> None:
    """Verify configs/nara.json loads and expands shared prefecture fields."""
    cfg = load_config("configs/nara.json")
    criteria = cfg.to_alert_criteria()
    stations = cfg.to_station_configs()

    assert criteria.municipality_name == "奈良県広域消防組合"
    assert criteria.season_start is not None
    assert criteria.season_start.to_tuple() == (1, 1)
    assert criteria.season_end is not None
    assert criteria.season_end.to_tuple() == (5, 31)
    assert criteria.precip_3d_max_mm == 1.0
    assert criteria.precip_30d_max_mm == 30.0

    assert len(stations) == 6
    assert all(st.prefecture_code == "290000" for st in stations)
    assert all(st.prec_no == "64" for st in stations)
    assert stations[-1].station_name == "風屋"
    assert stations[-1].block_no == "1228"


def test_load_config_validation_errors(tmp_path: Path) -> None:
    """Verify invalid month or empty stations triggers ValidationError."""
    bad_empty_stations = tmp_path / "empty.json"
    bad_empty_stations.write_text(
        json.dumps(
            {
                "municipality_name": "テスト消防本部",
                "prefecture_code": "260000",
                "prec_no": "61",
                "criteria": {"precip_3d_max_mm": 1.0},
                "stations": [],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValidationError):
        load_config(bad_empty_stations)

    bad_month = tmp_path / "bad_month.json"
    bad_month.write_text(
        json.dumps(
            {
                "municipality_name": "テスト消防本部",
                "prefecture_code": "260000",
                "prec_no": "61",
                "criteria": {
                    "season_start": {"month": 13, "day": 1},
                },
                "stations": [
                    {
                        "zone_name": "全域",
                        "station_id": "61286",
                        "station_name": "京都",
                        "block_no": "47759",
                        "warning_area_code": "260010",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValidationError):
        load_config(bad_month)


def test_cli_with_custom_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify CLI runs with --config without touching live JMA endpoints."""
    custom_cfg = tmp_path / "kyoto.json"
    custom_cfg.write_text(
        json.dumps(
            {
                "municipality_name": "京都市消防局テスト",
                "prefecture_code": "260000",
                "prec_no": "61",
                "criteria": {
                    "precip_3d_max_mm": 1.0,
                    "precip_30d_max_mm": 30.0,
                },
                "stations": [
                    {
                        "zone_name": "市内全域",
                        "station_id": "61286",
                        "station_name": "京都",
                        "block_no": "47759",
                        "warning_area_code": "260010",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    fixed_time = datetime(2026, 3, 15, 12, 0, tzinfo=JST)

    def fake_run_evaluation(
        criteria: object,
        stations: object,
        history_path: Path = Path("data/precip_history.json"),
    ) -> tuple[datetime, list[EvaluationResult]]:
        return (
            fixed_time,
            [
                EvaluationResult(
                    municipality_name="京都市消防局テスト",
                    zone_name="市内全域",
                    station_id="61286",
                    station_name="京都",
                    evaluated_at=fixed_time,
                    level=AlertLevel.ADVISORY,
                    reasons=["前3日降水量 0.0mm <= 1.0mm"],
                )
            ],
        )

    monkeypatch.setattr(main_module, "run_evaluation", fake_run_evaluation)

    exit_code = main_module.main(
        ["--config", str(custom_cfg), "--history", str(tmp_path / "hist.json")]
    )
    captured = capsys.readouterr()

    assert exit_code == 0
    assert "京都市消防局テスト" in captured.out
    assert "林野火災注意報 (ADVISORY)" in captured.out
    assert "出典: 気象庁ホームページ（気象庁データを加工して作成）" in captured.out


def test_cli_with_missing_or_invalid_config(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify CLI exits with code 1 on missing file or invalid schema."""
    missing_path = tmp_path / "does_not_exist.json"
    code_missing = main_module.main(["--config", str(missing_path)])
    out_missing = capsys.readouterr().out
    assert code_missing == 1
    assert "[ERROR] 設定ファイルの読み込みに失敗しました" in out_missing

    invalid_path = tmp_path / "invalid.json"
    invalid_path.write_text('{"municipality_name": "不完全"}', encoding="utf-8")
    code_invalid = main_module.main(["--config", str(invalid_path)])
    out_invalid = capsys.readouterr().out
    assert code_invalid == 1
    assert "[ERROR] 設定ファイルの形式が不正です" in out_invalid
