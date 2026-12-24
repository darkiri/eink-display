"""Fail-closed environment configuration for eink-server.

``EINK_API_KEY`` is always required on startup. The Home Assistant (``HA_*``)
and DB OpenBoards (``DB_*``) backend groups are independently optional:

- Leaving an entire group unset disables that backend cleanly (allowing
  standalone no-data operation).
- Providing only part of a group, or leaving secrets blank/whitespace, fails
  closed on startup.
"""

from __future__ import annotations

import json
import re
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

ENTITY_ID_PATTERN = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
SENSOR_ENTITY_PATTERN = re.compile(r"^sensor\.[a-z0-9_]+$")
WEATHER_ENTITY_PATTERN = re.compile(r"^weather\.[a-z0-9_]+$")
WEBHOOK_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,128}$")


def _validate_secret(value: SecretStr, *, min_length: int = 1) -> SecretStr:
    raw = value.get_secret_value().strip()
    if len(raw) < min_length:
        raise ValueError(f"Secret must be at least {min_length} characters long")
    return SecretStr(raw)


def _blank_to_none(value: Any) -> Any:
    if isinstance(value, str) and not value.strip():
        return None
    if isinstance(value, SecretStr) and not value.get_secret_value().strip():
        return None
    return value


class RadiatorSensorPair(BaseModel):
    """Home Assistant entity pair for one radiator-adjacent thermostat."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    temp: str
    humidity: str

    @field_validator("temp", "humidity")
    @classmethod
    def _validate_sensor_entity(cls, value: str) -> str:
        cleaned = value.strip()
        if not SENSOR_ENTITY_PATTERN.match(cleaned):
            raise ValueError(f"Invalid Home Assistant sensor entity ID: {cleaned!r}")
        return cleaned


class Settings(BaseSettings):
    """Validated runtime settings loaded strictly from environment / .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
        frozen=True,
    )

    # Server & Security (always required)
    eink_api_key: SecretStr = Field(alias="EINK_API_KEY")
    tz: str = Field(default="Europe/Berlin", alias="TZ")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO",
        alias="LOG_LEVEL",
    )
    host: str = Field(default="127.0.0.1", alias="HOST")
    port: int = Field(default=8085, ge=1, le=65535, alias="PORT")
    rate_limit_per_minute: int = Field(default=60, ge=5, le=600, alias="RATE_LIMIT_PER_MINUTE")

    # Home Assistant (optional all-or-nothing backend group)
    ha_base_url: AnyHttpUrl | None = Field(default=None, alias="HA_BASE_URL")
    ha_token: SecretStr | None = Field(default=None, alias="HA_TOKEN")
    ha_room_temp_entity: str | None = Field(default=None, alias="HA_ROOM_TEMP_ENTITY")
    ha_radiator_sensors: tuple[RadiatorSensorPair, ...] | None = Field(
        default=None,
        alias="HA_RADIATOR_SENSORS_JSON",
    )
    ha_dwd_weather_entity: str | None = Field(default=None, alias="HA_DWD_WEATHER_ENTITY")
    ha_dwd_warnings_entity: str | None = Field(default=None, alias="HA_DWD_WARNINGS_ENTITY")
    ha_dwd_advance_warnings_entity: str | None = Field(
        default=None,
        alias="HA_DWD_ADVANCE_WARNINGS_ENTITY",
    )
    ha_telemetry_webhook_id: str | None = Field(default=None, alias="HA_TELEMETRY_WEBHOOK_ID")

    # DB OpenBoards API v1 (optional all-or-nothing backend group, no fallback)
    db_client_id: SecretStr | None = Field(default=None, alias="DB_CLIENT_ID")
    db_api_key: SecretStr | None = Field(default=None, alias="DB_API_KEY")
    db_eva_number: str = Field(default="8004249", pattern=r"^\d{7}$", alias="DB_EVA_NUMBER")
    db_openboards_url: AnyHttpUrl = Field(
        default=AnyHttpUrl(
            "https://apis.deutschebahn.com/db-api-marketplace/apis/open-boards/v1/departures"
        ),
        alias="DB_OPENBOARDS_URL",
    )

    @property
    def ha_enabled(self) -> bool:
        """Return True when the Home Assistant backend group is configured."""
        return self.ha_base_url is not None

    @property
    def db_enabled(self) -> bool:
        """Return True when the DB OpenBoards backend group is configured."""
        return self.db_client_id is not None and self.db_api_key is not None

    @property
    def ha_base_url_str(self) -> str | None:
        """Return HA base URL without a trailing slash, or None if disabled."""
        if self.ha_base_url is None:
            return None
        return str(self.ha_base_url).rstrip("/")

    @field_validator("eink_api_key")
    @classmethod
    def _validate_eink_api_key(cls, value: SecretStr) -> SecretStr:
        return _validate_secret(value, min_length=16)

    @field_validator(
        "ha_base_url",
        "ha_room_temp_entity",
        "ha_radiator_sensors",
        "ha_dwd_weather_entity",
        "ha_dwd_warnings_entity",
        "ha_dwd_advance_warnings_entity",
        "ha_telemetry_webhook_id",
        "ha_token",
        "db_client_id",
        "db_api_key",
        mode="before",
    )
    @classmethod
    def _empty_optional_to_none(cls, value: Any) -> Any:
        return _blank_to_none(value)

    @field_validator("ha_token", "db_client_id", "db_api_key")
    @classmethod
    def _validate_optional_secrets(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        return _validate_secret(value, min_length=1)

    @field_validator("tz")
    @classmethod
    def _validate_timezone(cls, value: str) -> str:
        cleaned = value.strip()
        try:
            ZoneInfo(cleaned)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Unknown IANA timezone: {cleaned!r}") from exc
        return cleaned

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().upper()
        return value

    @field_validator("ha_room_temp_entity")
    @classmethod
    def _validate_room_temp_entity(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not ENTITY_ID_PATTERN.match(cleaned):
            raise ValueError(f"Invalid Home Assistant entity ID: {cleaned!r}")
        return cleaned

    @field_validator("ha_dwd_weather_entity")
    @classmethod
    def _validate_weather_entity(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not WEATHER_ENTITY_PATTERN.match(cleaned):
            raise ValueError(f"Invalid Home Assistant weather entity ID: {cleaned!r}")
        return cleaned

    @field_validator("ha_dwd_warnings_entity", "ha_dwd_advance_warnings_entity")
    @classmethod
    def _validate_warnings_entity(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not SENSOR_ENTITY_PATTERN.match(cleaned):
            raise ValueError(f"Invalid Home Assistant warnings sensor entity ID: {cleaned!r}")
        return cleaned

    @field_validator("ha_radiator_sensors", mode="before")
    @classmethod
    def _parse_radiator_sensors(cls, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
            except json.JSONDecodeError as exc:
                raise ValueError("HA_RADIATOR_SENSORS_JSON must be valid JSON") from exc
            value = parsed
        if not isinstance(value, (list, tuple)):
            raise ValueError("HA_RADIATOR_SENSORS_JSON must be a JSON array")
        if len(value) != 3:
            raise ValueError("HA_RADIATOR_SENSORS_JSON must contain exactly 3 radiator sensor pairs")
        return value

    @field_validator("ha_telemetry_webhook_id")
    @classmethod
    def _validate_webhook_id(cls, value: str | None) -> str | None:
        if value is not None and not WEBHOOK_ID_PATTERN.match(value):
            raise ValueError("HA_TELEMETRY_WEBHOOK_ID contains disallowed characters or invalid length")
        return value

    @field_validator("db_openboards_url")
    @classmethod
    def _enforce_https_db_url(cls, value: AnyHttpUrl) -> AnyHttpUrl:
        if value.scheme != "https":
            raise ValueError("DB_OPENBOARDS_URL must use https://")
        return value

    @model_validator(mode="after")
    def _validate_backend_groups(self) -> Settings:
        ha_core = (
            ("HA_BASE_URL", self.ha_base_url),
            ("HA_TOKEN", self.ha_token),
            ("HA_RADIATOR_SENSORS_JSON", self.ha_radiator_sensors),
            ("HA_DWD_WEATHER_ENTITY", self.ha_dwd_weather_entity),
            ("HA_DWD_WARNINGS_ENTITY", self.ha_dwd_warnings_entity),
        )
        ha_optional = (
            ("HA_ROOM_TEMP_ENTITY", self.ha_room_temp_entity),
            ("HA_DWD_ADVANCE_WARNINGS_ENTITY", self.ha_dwd_advance_warnings_entity),
            ("HA_TELEMETRY_WEBHOOK_ID", self.ha_telemetry_webhook_id),
        )
        ha_set = [name for name, val in ha_core if val is not None]
        if 0 < len(ha_set) < len(ha_core):
            ha_missing = [name for name, val in ha_core if val is None]
            raise ValueError(
                f"Home Assistant backend group is partially configured; missing: {', '.join(ha_missing)}"
            )
        if not ha_set:
            orphans = [name for name, val in ha_optional if val is not None]
            if orphans:
                raise ValueError(
                    f"{', '.join(orphans)} requires the Home Assistant backend group to be configured"
                )

        db_core = (
            ("DB_CLIENT_ID", self.db_client_id),
            ("DB_API_KEY", self.db_api_key),
        )
        db_set = [name for name, val in db_core if val is not None]
        if 0 < len(db_set) < len(db_core):
            db_missing = [name for name, val in db_core if val is None]
            raise ValueError(
                f"DB OpenBoards backend group is partially configured; missing: {', '.join(db_missing)}"
            )

        return self
