"""Compact external configuration schema and loader for wildfire_alert."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from wildfire_alert.fetcher import StationConfig
from wildfire_alert.models import AlertCriteria, MonthDay


class CriteriaSettings(BaseModel):
    """Threshold and active season settings in external JSON."""

    season_start: MonthDay | None = None
    season_end: MonthDay | None = None
    exclude_if_snow_cover: bool = True
    exclude_today_precip_min_mm: float | None = Field(default=None, ge=0.0)
    precip_3d_max_mm: float | None = Field(default=None, ge=0.0)
    precip_30d_max_mm: float | None = Field(default=None, ge=0.0)
    advisory_requires_dry_advisory: bool = False
    effective_humidity_max_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    min_humidity_max_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    warning_requires_gale_advisory: bool = False
    warning_max_wind_speed_min_ms: float | None = Field(default=None, ge=0.0)


class StationEntry(BaseModel):
    """Per-station fields without repeated prefecture-level codes."""

    zone_name: str
    station_id: str
    station_name: str
    block_no: str
    warning_area_code: str


class AppConfig(BaseModel):
    """Top-level configuration combining shared metadata, criteria, and stations."""

    municipality_name: str
    prefecture_code: str
    prec_no: str
    criteria: CriteriaSettings
    stations: list[StationEntry] = Field(min_length=1)

    def to_alert_criteria(self) -> AlertCriteria:
        """Build an AlertCriteria instance for the evaluation engine."""
        return AlertCriteria(
            municipality_name=self.municipality_name,
            season_start=self.criteria.season_start,
            season_end=self.criteria.season_end,
            exclude_if_snow_cover=self.criteria.exclude_if_snow_cover,
            exclude_today_precip_min_mm=self.criteria.exclude_today_precip_min_mm,
            precip_3d_max_mm=self.criteria.precip_3d_max_mm,
            precip_30d_max_mm=self.criteria.precip_30d_max_mm,
            advisory_requires_dry_advisory=(
                self.criteria.advisory_requires_dry_advisory
            ),
            effective_humidity_max_pct=self.criteria.effective_humidity_max_pct,
            min_humidity_max_pct=self.criteria.min_humidity_max_pct,
            warning_requires_gale_advisory=(
                self.criteria.warning_requires_gale_advisory
            ),
            warning_max_wind_speed_min_ms=(
                self.criteria.warning_max_wind_speed_min_ms
            ),
        )

    def to_station_configs(self) -> list[StationConfig]:
        """Expand shared prefecture fields into full StationConfig objects."""
        return [
            StationConfig(
                zone_name=s.zone_name,
                station_id=s.station_id,
                station_name=s.station_name,
                prefecture_code=self.prefecture_code,
                warning_area_code=s.warning_area_code,
                prec_no=self.prec_no,
                block_no=s.block_no,
            )
            for s in self.stations
        ]


def load_config(path: str | Path) -> AppConfig:
    """Load and validate an AppConfig from a JSON file."""
    raw_json = Path(path).read_text(encoding="utf-8")
    return AppConfig.model_validate_json(raw_json)
