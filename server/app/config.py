"""Fail-closed environment configuration for eink-server."""

from __future__ import annotations

import json
import re
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, SecretStr, field_validator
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

    # Server & Security
    eink_api_key: SecretStr = Field(alias="EINK_API_KEY")
    tz: str = Field(default="Europe/Berlin", alias="TZ")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO",
        alias="LOG_LEVEL",
    )
    host: str = Field(default="127.0.0.1", alias="HOST")
    port: int = Field(default=8085, ge=1, le=65535, alias="PORT")

    # Home Assistant
    ha_base_url: AnyHttpUrl = Field(alias="HA_BASE_URL")
    ha_token: SecretStr = Field(alias="HA_TOKEN")
    ha_room_temp_entity: str = Field(alias="HA_ROOM_TEMP_ENTITY")
    ha_radiator_sensors: tuple[RadiatorSensorPair, ...] = Field(alias="HA_RADIATOR_SENSORS_JSON")
    ha_dwd_weather_entity: str = Field(alias="HA_DWD_WEATHER_ENTITY")
    ha_dwd_warnings_entity: str = Field(alias="HA_DWD_WARNINGS_ENTITY")
    ha_telemetry_webhook_id: str | None = Field(default=None, alias="HA_TELEMETRY_WEBHOOK_ID")

    # DB OpenBoards API v1 (sole S-Bahn data source, no fallback)
    db_client_id: SecretStr = Field(alias="DB_CLIENT_ID")
    db_api_key: SecretStr = Field(alias="DB_API_KEY")
    db_eva_number: str = Field(default="8004249", pattern=r"^\d{7}$", alias="DB_EVA_NUMBER")
    db_openboards_url: AnyHttpUrl = Field(
        default=AnyHttpUrl(
            "https://apis.deutschebahn.com/db-api-marketplace/apis/open-boards/v1/departures"
        ),
        alias="DB_OPENBOARDS_URL",
    )

    @property
    def ha_base_url_str(self) -> str:
        """Return HA base URL without a trailing slash."""
        return str(self.ha_base_url).rstrip("/")

    @field_validator("eink_api_key")
    @classmethod
    def _validate_eink_api_key(cls, value: SecretStr) -> SecretStr:
        return _validate_secret(value, min_length=16)

    @field_validator("ha_token", "db_client_id", "db_api_key")
    @classmethod
    def _validate_required_secrets(cls, value: SecretStr) -> SecretStr:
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
    def _validate_room_temp_entity(cls, value: str) -> str:
        cleaned = value.strip()
        if not ENTITY_ID_PATTERN.match(cleaned):
            raise ValueError(f"Invalid Home Assistant entity ID: {cleaned!r}")
        return cleaned

    @field_validator("ha_dwd_weather_entity")
    @classmethod
    def _validate_weather_entity(cls, value: str) -> str:
        cleaned = value.strip()
        if not WEATHER_ENTITY_PATTERN.match(cleaned):
            raise ValueError(f"Invalid Home Assistant weather entity ID: {cleaned!r}")
        return cleaned

    @field_validator("ha_dwd_warnings_entity")
    @classmethod
    def _validate_warnings_entity(cls, value: str) -> str:
        cleaned = value.strip()
        if not SENSOR_ENTITY_PATTERN.match(cleaned):
            raise ValueError(f"Invalid Home Assistant warnings sensor entity ID: {cleaned!r}")
        return cleaned

    @field_validator("ha_radiator_sensors", mode="before")
    @classmethod
    def _parse_radiator_sensors(cls, value: Any) -> Any:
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

    @field_validator("ha_telemetry_webhook_id", mode="before")
    @classmethod
    def _normalize_webhook_id(cls, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, str):
            cleaned = value.strip()
            return cleaned or None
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
