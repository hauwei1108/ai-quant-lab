"""Bot 設定檔：一個策略一個 bot，一個 bot 一個設定檔。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any

import yaml


class ConfigError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


@dataclass(frozen=True)
class FillModel:
    slippage_points: float
    fee_twd_per_side: float
    point_value_twd: float
    quote_max_age_seconds: int


@dataclass(frozen=True)
class BotConfig:
    name: str
    strategy_id: str
    strategy_version: str
    plugin: str
    mode: str
    product: str
    maximum_contracts: int
    protective_stop_points: float
    maximum_planned_loss_twd: float
    fill: FillModel
    plugin_settings: dict[str, Any] = field(default_factory=dict)


_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")


def _number(raw: dict[str, Any], key: str, *, minimum: float) -> float:
    value = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < minimum:
        raise ConfigError("bot_config_invalid", f"{key} 必須是不小於 {minimum} 的數字")
    return float(value)


def load_config(path: str | Path) -> BotConfig:
    try:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError("bot_config_unreadable", "讀不到 bot 設定檔") from exc
    if not isinstance(raw, dict) or raw.get("bot_config_schema_version") != 1:
        raise ConfigError("bot_config_invalid", "bot 設定檔格式不符（bot_config_schema_version 必須是 1）")
    name = raw.get("name")
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ConfigError("bot_config_invalid", "name 只能用小寫英數與連字號")
    # 實單要經過下單閘門（Risk 加 Broker Tool），那一層還沒接上；在接上以前，
    # 任何不是 simulation 的設定都拒絕，bot 沒有任何送單能力。
    if raw.get("mode") != "simulation":
        raise ConfigError("bot_mode_unsupported", "目前只支援 mode: simulation；實單尚未開放")
    if raw.get("product") != "TMF":
        raise ConfigError("bot_config_invalid", "目前只支援 TMF")
    if raw.get("maximum_contracts") != 1:
        raise ConfigError("bot_config_invalid", "每個策略固定 1 口")
    fill_raw = raw.get("fill")
    if not isinstance(fill_raw, dict):
        raise ConfigError("bot_config_invalid", "缺少 fill 設定")
    fill = FillModel(
        slippage_points=_number(fill_raw, "slippage_points", minimum=0),
        fee_twd_per_side=_number(fill_raw, "fee_twd_per_side", minimum=0),
        point_value_twd=_number(fill_raw, "point_value_twd", minimum=1),
        quote_max_age_seconds=int(_number(fill_raw, "quote_max_age_seconds", minimum=1)),
    )
    stop = _number(raw, "protective_stop_points", minimum=1)
    planned = _number(raw, "maximum_planned_loss_twd", minimum=1)
    if stop * fill.point_value_twd > planned:
        raise ConfigError("bot_config_invalid", "停損點數換算的損失超過這個策略的計畫損失上限")
    for key in ("strategy_id", "strategy_version", "plugin"):
        if not isinstance(raw.get(key), str) or not raw[key]:
            raise ConfigError("bot_config_invalid", f"缺少 {key}")
    settings = raw.get("plugin_settings") or {}
    if not isinstance(settings, dict):
        raise ConfigError("bot_config_invalid", "plugin_settings 必須是對照表")
    return BotConfig(
        name=name,
        strategy_id=raw["strategy_id"],
        strategy_version=raw["strategy_version"],
        plugin=raw["plugin"],
        mode="simulation",
        product="TMF",
        maximum_contracts=1,
        protective_stop_points=stop,
        maximum_planned_loss_twd=planned,
        fill=fill,
        plugin_settings=settings,
    )


def clock_setting(settings: dict[str, Any], key: str) -> time:
    """策略外掛設定裡的一個時間，格式 HH:MM。"""
    try:
        return datetime.strptime(str(settings[key]), "%H:%M").time()
    except (KeyError, ValueError) as exc:
        raise ConfigError("bot_config_invalid", f"plugin_settings.{key} 必須是 HH:MM") from exc


def whole_setting(settings: dict[str, Any], key: str, minimum: int, maximum: int) -> int:
    """策略外掛設定裡的一個整數，要落在 minimum 至 maximum 之間。"""
    value = settings.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise ConfigError("bot_config_invalid", f"plugin_settings.{key} 必須是 {minimum} 至 {maximum} 的整數")
    return value


def grace_setting(settings: dict[str, Any]) -> timedelta:
    """進場時段有多長：判斷與報價的處理時間，1 至 600 秒。"""
    return timedelta(seconds=whole_setting(settings, "entry_grace_seconds", 1, 600))
