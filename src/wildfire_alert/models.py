"""Generic data models for municipal wildfire alert evaluation."""

from datetime import datetime
from enum import Enum
from pydantic import BaseModel, Field


class AlertLevel(str, Enum):
    """Wildfire alert severity levels."""

    NORMAL = "NORMAL"
    ADVISORY = "ADVISORY"  # 林野火災注意報
    WARNING = "WARNING"    # 林野火災警報


class MonthDay(BaseModel):
    """Calendar month and day without year for seasonal rules."""

    month: int = Field(..., ge=1, le=12)
    day: int = Field(..., ge=1, le=31)

    def to_tuple(self) -> tuple[int, int]:
        """Return (month, day) tuple for comparison."""
        return (self.month, self.day)


class WeatherObservation(BaseModel):
    """Observed weather metrics and active JMA advisories for a target zone."""

    zone_name: str = Field(..., description="Target area or zone name")
    station_id: str = Field(..., description="JMA 5-digit AMeDAS station ID")
    station_name: str = Field(..., description="Station display name")
    observed_at: datetime

    # 降水量データ
    precip_today_mm: float = Field(default=0.0, ge=0.0)
    precip_3d_mm: float | None = Field(default=None, ge=0.0)
    precip_30d_mm: float | None = Field(default=None, ge=0.0)

    # 湿度・風速データ
    min_humidity_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    effective_humidity_pct: float | None = Field(
        default=None, ge=0.0, le=100.0
    )
    max_wind_speed_ms: float | None = Field(default=None, ge=0.0)

    # 気象台発表の注意報・積雪状態
    is_dry_advisory: bool = False
    is_gale_advisory: bool = False
    has_snow_cover: bool = False


class AlertCriteria(BaseModel):
    """Configurable municipal ordinance thresholds for wildfire alerts."""

    municipality_name: str

    # 1. 発令期間（None の場合は通年対象）
    season_start: MonthDay | None = None
    season_end: MonthDay | None = None

    # 2. 除外・解除条件（いずれかを満たせば発令対象外）
    exclude_if_snow_cover: bool = True
    exclude_today_precip_min_mm: float | None = Field(default=None, ge=0.0)

    # 3. 林野火災注意報の条件（設定されているルールのいずれかを満たすと注意報）
    # 条件A: 前3日降水量 <= X かつ 前30日降水量 <= Y
    precip_3d_max_mm: float | None = Field(default=None, ge=0.0)
    precip_30d_max_mm: float | None = Field(default=None, ge=0.0)
    # 条件B: 前3日降水量 <= X かつ 乾燥注意報発表中
    advisory_requires_dry_advisory: bool = False
    # 条件C: 実効湿度 <= X かつ 最小湿度 <= Y（他自治体で一般的な基準用）
    effective_humidity_max_pct: float | None = Field(
        default=None, ge=0.0, le=100.0
    )
    min_humidity_max_pct: float | None = Field(
        default=None, ge=0.0, le=100.0
    )

    # 4. 林野火災警報への引き上げ条件（注意報条件を満たした上で追加される条件）
    warning_requires_gale_advisory: bool = False
    warning_max_wind_speed_min_ms: float | None = Field(default=None, ge=0.0)


class EvaluationResult(BaseModel):
    """Result of evaluating weather observations against alert criteria."""

    municipality_name: str
    zone_name: str
    station_id: str
    station_name: str
    evaluated_at: datetime
    level: AlertLevel
    reasons: list[str] = Field(default_factory=list)

    # 実測値と基準値のスナップショット（サマリー・通知出力用）
    precip_today_mm: float = 0.0
    precip_3d_mm: float | None = None
    precip_30d_mm: float | None = None
    precip_3d_max_mm: float | None = None
    precip_30d_max_mm: float | None = None
    is_dry_advisory: bool = False
    is_gale_advisory: bool = False
    has_snow_cover: bool = False
    is_in_season: bool = True
    reach_note: str | None = None
