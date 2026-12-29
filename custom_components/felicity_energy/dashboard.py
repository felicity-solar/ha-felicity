"""Automatic Lovelace dashboard for each Felicity Energy config entry."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from homeassistant.components.lovelace import LOVELACE_DATA
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_registry import EVENT_ENTITY_REGISTRY_UPDATED

from .const import (
    CONF_CREATE_DASHBOARD,
    CONF_PLANT_ID,
    DAY_ENERGY_SENSORS,
    DOMAIN,
    MONTH_ENERGY_SENSORS,
    SENSOR_ALARM,
    SENSOR_AMBIENT_TEMP,
    SENSOR_BATTERY_MAX_CHARGED_CURRENT,
    SENSOR_BATTERY_MAX_DISCHARGE_CURRENT,
    SENSOR_BATTERY_POWER,
    SENSOR_BATTERY_SOC,
    SENSOR_COLLECTOR_SN,
    SENSOR_DEVICE_MODEL,
    SENSOR_DEVICE_STATUS,
    SENSOR_FIRMWARE_VERSION,
    SENSOR_GEN_AUTO_EXIT_CHARGE_SOC,
    SENSOR_GEN_AUTO_START_CHARGE_SOC,
    SENSOR_GRID_AUTO_EXIT_CHARGE_SOC,
    SENSOR_GRID_AUTO_START_CHARGE_SOC,
    SENSOR_GRID_POWER,
    SENSOR_HEAT_SINK_TEMP,
    SENSOR_HOME_POWER,
    SENSOR_LAST_FAULT,
    SENSOR_OPERATED_MODE,
    SENSOR_PROBLEM,
    SENSOR_RATED_POWER,
    SENSOR_SOLAR_GENERATION_POWER,
    SENSOR_WORK_MODE,
    SUBENTRY_MODBUS_DEVICE,
    SUBENTRY_PLANT,
)

_LOGGER = logging.getLogger(__name__)


_TEXTS: dict[str, dict[str, str]] = {
    "en": {
        "overview": "Overview",
        "energy": "Energy",
        "diagnostics": "Diagnostics",
        "controls": "Controls",
        "settings": "Settings",
        "operating_mode": "Operating mode",
        "save_hint": "Changes are sent only when you press Save.",
        "save": "Save",
        "saving": "Saving…",
        "saved": "Saved - reading back within 30 s",
        "no_changes": "No changes",
        "save_failed": "Save failed",
        "unavailable": "unavailable",
        "unknown": "unknown",
        "applied": "Applied",
        "not_applied": "Not applied",
        "reading_back": "Reading back…",
        "controls_missing": "The control entities are not available yet.",
        "device": "Device",
        "all_diagnostics": "All diagnostic values",
        "live_power": "Live power",
        "power_history": "Power history (24 h)",
        "soc_history": "Battery state of charge (24 h)",
        "soc_percent": "SoC (%)",
        "device_messages": "Device messages (attributes)",
        "work_mode": "Work mode",
        "last_reported": "Last reported",
        "source": "Data source",
        "serial": "Serial number",
        "energy_counters": "Energy counters (today, kWh)",
        "month_suffix": " (month)",
        "daily_energy": "Daily energy (7 days)",
        "monthly_energy": "Monthly energy (12 months)",
        "power_balance": "Power balance (7 days, hourly average)",
        "model": "Model",
        "firmware": "Firmware",
        "rated_power": "Rated power",
        "status": "Status",
        "collector_sn": "Collector serial number",
        "operated_mode_setting": "Operating mode (setting)",
        "grid_start_soc": "Grid charging start SOC",
        "grid_exit_soc": "Grid charging stop SOC",
        "gen_start_soc": "Generator start SOC",
        "gen_exit_soc": "Generator stop SOC",
        "max_charge": "Max. charge current",
        "max_discharge": "Max. discharge current",
        "heat_sink_temp": "Heat sink temperature",
        "ambient_temp": "Ambient temperature",
        "solar": "Solar",
        "battery": "Battery",
        "grid": "Grid",
        "house_load": "House load",
        "soc": "State of charge",
        "problem": "Problem",
        "last_fault": "Last fault",
        "alarm": "Alarm",
        "battery_power": "Battery (+ charging / \u2212 discharging)",
        "grid_power": "Grid (+ import / \u2212 export)",
        "battery_soc": "Battery state of charge",
        "solar_pv": "Solar PV",
        "grid_import": "Grid import",
        "grid_export": "Grid export",
        "battery_charged": "Battery charged",
        "battery_discharged": "Battery discharged",
        "home_consumption": "Home consumption",
        "grid_start": "Grid charge start",
        "grid_exit": "Grid charge stop",
        "gen_start": "Generator start",
        "gen_exit": "Generator stop",
        "diagnostics_note": (
            "These values come from the Felicity Open API and are **read-only**. "
            "If an account is not enabled for the Open API, the sensors stay "
            "`unknown` \u2014 live values and energy counters keep running."
        ),
        "diagnostics_missing": (
            "> **Diagnostics unavailable.** Most common cause: the account is not "
            "enabled for the **Felicity Open API** \u2014 the cloud rejects access, "
            "the log shows `Open API rejected the token`.\n>\n"
            "> Live values and energy counters keep running independently. Felicity "
            "must enable the account for model, status and settings. "
            "If only the device is offline, the values fill in after the next poll."
        ),
        "controls_note": (
            "Edit the values and press **Save** in the form below. Only the changed "
            "fields are sent, in one request; the current values are read first and "
            "unchanged ones are skipped. At most two writes per minute and device. "
            "After 30 seconds the values are read back \u2014 if one did not change, "
            "the write failed. Masters and stand-alone devices only, never slaves."
        ),
    },
    "de": {
        "overview": "\u00dcbersicht",
        "energy": "Energie",
        "diagnostics": "Diagnose",
        "controls": "Steuerung",
        "settings": "Einstellungen",
        "operating_mode": "Betriebsmodus",
        "save_hint": "Änderungen werden erst mit Speichern gesendet.",
        "save": "Speichern",
        "saving": "Speichern…",
        "saved": "Gespeichert - Rücklesung in 30 s",
        "no_changes": "Keine Änderungen",
        "save_failed": "Speichern fehlgeschlagen",
        "unavailable": "nicht verfügbar",
        "unknown": "unbekannt",
        "applied": "Übernommen",
        "not_applied": "Nicht übernommen",
        "reading_back": "Rücklesung…",
        "controls_missing": "Die Steuerungs-Entities sind noch nicht verfügbar.",
        "device": "Ger\u00e4t",
        "all_diagnostics": "Alle Diagnosewerte",
        "live_power": "Live-Leistung",
        "power_history": "Leistungsverlauf (24 h)",
        "soc_history": "Batterieladezustand (24 h)",
        "soc_percent": "SoC (%)",
        "device_messages": "Ger\u00e4temeldungen (Attribute)",
        "work_mode": "Laufmodus",
        "last_reported": "Letzte Meldung",
        "source": "Datenquelle",
        "serial": "Seriennummer",
        "energy_counters": "Energiez\u00e4hler (heute, kWh)",
        "month_suffix": " (Monat)",
        "daily_energy": "Tagesenergie (7 Tage)",
        "monthly_energy": "Monatsenergie (12 Monate)",
        "power_balance": "Leistungsbilanz (7 Tage, Stundenmittel)",
        "model": "Modell",
        "firmware": "Firmware",
        "rated_power": "Nennleistung",
        "status": "Status",
        "collector_sn": "Collector-Seriennummer",
        "operated_mode_setting": "Betriebsmodus (Einstellung)",
        "grid_start_soc": "Netz-Ladestart-SOC",
        "grid_exit_soc": "Netz-Ladeende-SOC",
        "gen_start_soc": "Generator-Ladestart-SOC",
        "gen_exit_soc": "Generator-Ladeende-SOC",
        "max_charge": "Max. Ladestrom",
        "max_discharge": "Max. Entladestrom",
        "heat_sink_temp": "K\u00fchlk\u00f6rpertemperatur",
        "ambient_temp": "Umgebungstemperatur",
        "solar": "Solar",
        "battery": "Batterie",
        "grid": "Netz",
        "house_load": "Hauslast",
        "soc": "Ladezustand",
        "problem": "St\u00f6rung",
        "last_fault": "Letzte St\u00f6rung",
        "alarm": "Alarm",
        "battery_power": "Batterie (+ laden / \u2212 entladen)",
        "grid_power": "Netz (+ Bezug / \u2212 Einspeisung)",
        "battery_soc": "Batterieladezustand",
        "solar_pv": "Solar PV",
        "grid_import": "Netzbezug",
        "grid_export": "Netzeinspeisung",
        "battery_charged": "Batterie geladen",
        "battery_discharged": "Batterie entladen",
        "home_consumption": "Hausverbrauch",
        "grid_start": "Netz-Ladestart",
        "grid_exit": "Netz-Ladeende",
        "gen_start": "Generator-Ladestart",
        "gen_exit": "Generator-Ladeende",
        "diagnostics_note": (
            "Diese Werte kommen aus der Felicity Open API und sind **rein lesend**. "
            "Ist ein Konto nicht f\u00fcr die Open API freigeschaltet, bleiben die "
            "Sensoren `unknown` \u2014 die Live-Werte und die "
            "Energiez\u00e4hler laufen weiter."
        ),
        "diagnostics_missing": (
            "> **Diagnosewerte nicht verf\u00fcgbar.** H\u00e4ufigste Ursache: Das "
            "Konto ist nicht f\u00fcr die **Felicity Open API** freigeschaltet "
            "\u2014 die Cloud lehnt den Zugriff ab, im Protokoll steht "
            "`Open API rejected the token`.\n>\n"
            "> Live-Werte und Energiez\u00e4hler laufen unabh\u00e4ngig davon weiter. "
            "F\u00fcr Modell, Status und Einstellungen muss Felicity das "
            "Konto freischalten. Ist nur das Ger\u00e4t offline, f\u00fcllen sich die "
            "Werte nach dem n\u00e4chsten Poll."
        ),
        "controls_note": (
            "Werte im Formular unten \u00e4ndern und **Speichern** dr\u00fccken. Es "
            "gehen nur die ge\u00e4nderten Felder in einer Anfrage raus; vorher wird "
            "der aktuelle Wert gelesen und ein bereits gesetzter Wert "
            "\u00fcbersprungen. Maximal zwei Schreibvorg\u00e4nge pro Minute und "
            "Ger\u00e4t. Nach 30 Sekunden wird zur\u00fcckgelesen \u2014 bleibt ein "
            "Wert gleich, ist der Schreibvorgang gescheitert. Nur Master und "
            "Stand-alone-Ger\u00e4te, nie Slaves."
        ),
    },
    "zh": {
        "overview": "总览",
        "energy": "能源",
        "diagnostics": "诊断",
        "controls": "控制",
        "settings": "设置",
        "operating_mode": "运行模式",
        "save_hint": "更改只在按下保存后发送。",
        "save": "保存",
        "saving": "正在保存…",
        "saved": "已保存 – 30 秒内回读",
        "no_changes": "没有更改",
        "save_failed": "保存失败",
        "unavailable": "不可用",
        "unknown": "未知",
        "applied": "已生效",
        "not_applied": "未生效",
        "reading_back": "正在回读…",
        "controls_missing": "控制实体尚不可用。",
        "device": "设备",
        "all_diagnostics": "所有诊断值",
        "live_power": "实时功率",
        "power_history": "功率历史（24 小时）",
        "soc_history": "电池电量（24 小时）",
        "soc_percent": "电池电量 (%)",
        "device_messages": "设备信息（属性）",
        "work_mode": "工作模式",
        "last_reported": "最后上报",
        "source": "数据来源",
        "serial": "序列号",
        "energy_counters": "电能计量（当日，kWh）",
        "month_suffix": "（本月）",
        "daily_energy": "每日电量（7 天）",
        "monthly_energy": "每月电量（12 个月）",
        "power_balance": "功率平衡（7 天，每小时平均）",
        "model": "型号",
        "firmware": "固件",
        "rated_power": "额定功率",
        "status": "状态",
        "collector_sn": "采集器序列号",
        "operated_mode_setting": "运行模式（设置）",
        "grid_start_soc": "电网充电开始电量",
        "grid_exit_soc": "电网充电结束电量",
        "gen_start_soc": "发电机开始电量",
        "gen_exit_soc": "发电机结束电量",
        "max_charge": "最大充电电流",
        "max_discharge": "最大放电电流",
        "heat_sink_temp": "散热器温度",
        "ambient_temp": "环境温度",
        "solar": "光伏",
        "battery": "电池",
        "grid": "电网",
        "house_load": "家庭负载",
        "soc": "电池电量",
        "problem": "故障",
        "last_fault": "最近故障",
        "alarm": "告警",
        "battery_power": "电池（+ 充电 / − 放电）",
        "grid_power": "电网（+ 输入 / − 输出）",
        "battery_soc": "电池电量",
        "solar_pv": "光伏发电",
        "grid_import": "电网输入",
        "grid_export": "电网输出",
        "battery_charged": "电池充电",
        "battery_discharged": "电池放电",
        "home_consumption": "家庭用电",
        "grid_start": "电网开始",
        "grid_exit": "电网结束",
        "gen_start": "发电机开始",
        "gen_exit": "发电机结束",
        "diagnostics_note": (
            "> 这些值来自 Felicity Open API，**只读**。若账号未开通 Open API，"
            "传感器会保持 `unknown`，实时值和电能计量不受影响。"
        ),
        "diagnostics_missing": (
            "> **诊断不可用。** 最常见原因：账号未开通 **Felicity Open API**。\n>\n"
            "> 实时值和电能计量仍会继续运行。Felicity 需为账号开通型号、状态和"
            "设置权限。"
            "若只是设备离线，下一次轮询后数值会自动补上。"
        ),
        "controls_note": (
            "修改数值后请点击下方**保存**。只发送更改过的字段；写入前先读取当前值。"
            "每台设备每分钟最多两次写入。30 秒后会回读——若数值未变，说明写入未成功。"
            "仅支持主机和独立设备，从不写入从机。"
        ),
    },
}


def _texts(hass: HomeAssistant) -> dict[str, str]:
    """Dashboard copy in the Home Assistant UI language."""
    language = str(getattr(hass.config, "language", "en")).lower()
    if language.startswith("zh"):
        return _TEXTS["zh"]
    return _TEXTS["de" if language.startswith("de") else "en"]


def _url_path(subentry: ConfigSubentry) -> str:
    """Stable URL path derived from the subentry ID (first 8 chars)."""
    return f"{DOMAIN}-{subentry.subentry_id[:8].lower()}"


def _entity_ids(
    hass: HomeAssistant, entry: ConfigEntry, subentry: ConfigSubentry
) -> dict[str, str]:
    """Return sensor_key → entity_id from the entity registry."""
    registry = er.async_get(hass)
    result: dict[str, str] = {}
    entities = list(er.async_entries_for_config_entry(registry, entry.entry_id))
    scoped = [e for e in entities if e.config_subentry_id == subentry.subentry_id]
    # Entities created before the subentry association existed (or by a test
    # double without one) carry no subentry id; they belong to the only plant.
    if not scoped:
        scoped = [e for e in entities if e.config_subentry_id is None]
    for entity in scoped:
        if entity.domain in ("sensor", "binary_sensor") and entity.unique_id:
            unique_id = entity.unique_id
            prefix = f"{subentry.subentry_id}_"
            if not unique_id.startswith(prefix):
                prefix = f"{entry.entry_id}_"
            sensor_key = unique_id.removeprefix(prefix)
            result[sensor_key] = entity.entity_id
    return result


def _child_device_subentries(
    entry: ConfigEntry, plant: ConfigSubentry
) -> list[ConfigSubentry]:
    """Device subentries belonging to a plant (Modbus multi-inverter)."""
    plant_id = str(plant.data.get(CONF_PLANT_ID) or "")
    return [
        sub
        for sub in entry.subentries.values()
        if sub.subentry_type == SUBENTRY_MODBUS_DEVICE
        and str(sub.data.get(CONF_PLANT_ID) or "") == plant_id
    ]


def _aggregate_device_ids(
    hass: HomeAssistant, entry: ConfigEntry, plant: ConfigSubentry
) -> dict[str, str]:
    """Merge entity ids of all child inverters into the plant dashboard.

    Plant totals come from the plant coordinator (already in ``plant``), while
    device-level and energy sensors live on each device subentry. A shared key
    keeps the first inverter's entity so the cards stay deterministic.
    """
    merged: dict[str, str] = {}
    for device in _child_device_subentries(entry, plant):
        for key, entity_id in _entity_ids(hass, entry, device).items():
            merged.setdefault(key, entity_id)
    return merged


_CONTROL_ENTITY_KEYS = (
    "select_operated_mode",
    "number_grid_auto_start_charge_soc",
    "number_grid_auto_exit_charge_soc",
    "number_gen_auto_start_charge_soc",
    "number_gen_auto_exit_charge_soc",
    "number_battery_max_charged_current",
    "number_battery_max_discharge_current",
)


def _control_entity_ids(
    hass: HomeAssistant, entry: ConfigEntry, subentry: ConfigSubentry
) -> dict[str, str]:
    """Return the opt-in control entities (select/number) of this plant."""
    registry = er.async_get(hass)
    result: dict[str, str] = {}
    prefix = f"{subentry.subentry_id}_"
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.domain not in ("select", "number") or not entity.unique_id:
            continue
        if not entity.unique_id.startswith(prefix):
            continue
        key = entity.unique_id.removeprefix(prefix)
        if key in _CONTROL_ENTITY_KEYS:
            result[key] = entity.entity_id
    return result


def _power_series(eid: Callable[[str], str], texts: dict[str, str]) -> list[dict]:
    """Solar, battery and grid as a statistics series (used twice)."""
    return [
        {"entity": eid(SENSOR_SOLAR_GENERATION_POWER), "name": texts["solar_pv"]},
        {"entity": eid(SENSOR_BATTERY_POWER), "name": texts["battery"]},
        {"entity": eid(SENSOR_GRID_POWER), "name": texts["grid"]},
    ]


def _known_only(card: dict, entity: str, *, show_when: str = "known") -> dict:
    """Make a card depend on an entity's state.

    ``show_when="known"`` (default) hides the card while its entity has no
    value: the gauge card renders "Entity is non-numeric" for ``unknown`` and
    "Entity not available" for ``unavailable``, which is the normal state of the
    Open API diagnostics on accounts that are not enabled for it.

    ``show_when="unknown"`` does the opposite: it shows the card only while the
    value is missing, which is how an explanatory note appears exactly when it
    applies.
    """
    if show_when == "unknown":
        conditions = [{"condition": "state", "entity": entity, "state": "unknown"}]
    else:
        conditions = [
            {"condition": "state", "entity": entity, "state_not": "unknown"},
            {"condition": "state", "entity": entity, "state_not": "unavailable"},
        ]
    return {"type": "conditional", "conditions": conditions, "card": card}


def _gauge(
    eid: Callable[[str], str],
    key: str,
    name: str,
    *,
    maximum: float,
    unit: str | None = None,
) -> dict:
    """Build a gauge card for a setting value (SOC limit, current limit)."""
    entity = eid(key)
    card: dict = {
        "type": "gauge",
        "entity": entity,
        "name": name,
        "min": 0,
        "max": maximum,
    }
    if unit is not None:
        card["unit"] = unit
    return _known_only(card, entity)


def _device_rows(eid: Callable[[str], str], texts: dict[str, str]) -> list[dict]:
    """The device info rows of the diagnostics view."""
    return [
        {"entity": eid(SENSOR_DEVICE_MODEL), "name": texts["model"]},
        {"entity": eid(SENSOR_FIRMWARE_VERSION), "name": texts["firmware"]},
        {"entity": eid(SENSOR_RATED_POWER), "name": texts["rated_power"]},
        {"entity": eid(SENSOR_DEVICE_STATUS), "name": texts["status"]},
        {"entity": eid(SENSOR_COLLECTOR_SN), "name": texts["collector_sn"]},
        {"entity": eid(SENSOR_OPERATED_MODE), "name": texts["operated_mode_setting"]},
    ]


def _diagnostic_rows(eid: Callable[[str], str], texts: dict[str, str]) -> list[dict]:
    """All Open API diagnostic sensors as entity rows."""
    return [
        *_device_rows(eid, texts),
        {"entity": eid(SENSOR_LAST_FAULT), "name": texts["last_fault"]},
        {
            "entity": eid(SENSOR_GRID_AUTO_START_CHARGE_SOC),
            "name": texts["grid_start_soc"],
        },
        {
            "entity": eid(SENSOR_GRID_AUTO_EXIT_CHARGE_SOC),
            "name": texts["grid_exit_soc"],
        },
        {
            "entity": eid(SENSOR_GEN_AUTO_START_CHARGE_SOC),
            "name": texts["gen_start_soc"],
        },
        {
            "entity": eid(SENSOR_GEN_AUTO_EXIT_CHARGE_SOC),
            "name": texts["gen_exit_soc"],
        },
        {
            "entity": eid(SENSOR_BATTERY_MAX_CHARGED_CURRENT),
            "name": texts["max_charge"],
        },
        {
            "entity": eid(SENSOR_BATTERY_MAX_DISCHARGE_CURRENT),
            "name": texts["max_discharge"],
        },
        {
            "entity": eid(SENSOR_HEAT_SINK_TEMP),
            "name": texts["heat_sink_temp"],
        },
        {
            "entity": eid(SENSOR_AMBIENT_TEMP),
            "name": texts["ambient_temp"],
        },
    ]


def _dashboard_config(
    hass: HomeAssistant, entry: ConfigEntry, subentry: ConfigSubentry
) -> dict:
    """Return the Lovelace config dict for this entry.

    The dashboard is the showcase for the integration: it uses every sensor
    the entry provides. Views: live overview, energy history, diagnostics.
    A value that is missing renders as ``unknown`` in Home Assistant — the
    dashboard never substitutes a zero.
    """
    ids = _entity_ids(hass, entry, subentry)
    for key, entity_id in _aggregate_device_ids(hass, entry, subentry).items():
        ids.setdefault(key, entity_id)

    def eid(key: str) -> str:
        fallback = f"sensor.{DOMAIN}_{key}"
        if key not in ids:
            # The entity registry may not be ready yet (startup) or the sensor
            # may be missing; keep the card but make the reason traceable.
            _LOGGER.debug("Dashboard: no entity registered for %s yet", key)
            return fallback
        return ids[key]

    texts = _texts(hass)
    views = [
        _overview_view(eid, texts),
        _energy_view(eid, texts),
        _diagnostics_view(eid, texts),
    ]
    child_devices = _child_device_subentries(entry, subentry)
    if child_devices:
        # Local TCP plants own one device subentry per inverter; each editable
        # controls page targets exactly one device (the service needs its
        # device_key) and uses the same card as the cloud controls page.
        for device in child_devices:
            device_ids = _control_entity_ids(hass, entry, device)
            if not device_ids:
                continue
            path = (
                "controls"
                if not any(view["path"].startswith("controls") for view in views)
                else f"controls-{device.subentry_id[:8].lower()}"
            )
            views.append(
                _controls_view(
                    entry,
                    subentry,
                    device_ids,
                    texts,
                    device_key=device.subentry_id,
                    path=path,
                )
            )
    else:
        control_ids = _control_entity_ids(hass, entry, subentry)
        if control_ids:
            views.append(_controls_view(entry, subentry, control_ids, texts))
    return {
        "title": subentry.title or entry.title,
        "views": views,
    }


def _overview_view(eid: Callable[[str], str], texts: dict[str, str]) -> dict:
    """Live power flow plus the device-reported attributes."""
    return {
        "title": texts["overview"],
        "path": "overview",
        "icon": "mdi:solar-power-variant",
        "cards": [
            {
                "type": "grid",
                # Two columns keep the tile names and values readable on phones
                # (four columns truncated them, especially in Firefox).
                "columns": 2,
                "square": False,
                "cards": [
                    {
                        "type": "tile",
                        "entity": eid(SENSOR_SOLAR_GENERATION_POWER),
                        "name": texts["solar"],
                        "icon": "mdi:solar-power",
                        "color": "amber",
                    },
                    {
                        "type": "tile",
                        "entity": eid(SENSOR_BATTERY_POWER),
                        "name": texts["battery"],
                        # No fixed icon: the sensor provides the directional
                        # charging/discharging icon.
                        "color": "green",
                    },
                    {
                        "type": "tile",
                        "entity": eid(SENSOR_GRID_POWER),
                        "name": texts["grid"],
                        # Same: import/export icon comes from the sensor.
                        "color": "blue",
                    },
                    {
                        "type": "tile",
                        "entity": eid(SENSOR_HOME_POWER),
                        "name": texts["house_load"],
                        "icon": "mdi:home-lightning-bolt",
                        "color": "orange",
                    },
                    {
                        "type": "tile",
                        "entity": eid(SENSOR_BATTERY_SOC),
                        "name": texts["soc"],
                        "icon": "mdi:battery-heart-variant",
                        "color": "teal",
                    },
                    {
                        "type": "tile",
                        "entity": eid(SENSOR_PROBLEM),
                        "name": texts["problem"],
                        "icon": "mdi:alert-circle-outline",
                    },
                    {
                        "type": "tile",
                        "entity": eid(SENSOR_ALARM),
                        "name": texts["alarm"],
                        "icon": "mdi:alert-outline",
                    },
                ],
            },
            {
                "type": "entities",
                "title": texts["live_power"],
                "state_color": True,
                "entities": [
                    {
                        "entity": eid(SENSOR_SOLAR_GENERATION_POWER),
                        "name": texts["solar_pv"],
                    },
                    {
                        "entity": eid(SENSOR_BATTERY_POWER),
                        "name": texts["battery_power"],
                    },
                    {
                        "entity": eid(SENSOR_GRID_POWER),
                        "name": texts["grid_power"],
                    },
                    {
                        "entity": eid(SENSOR_HOME_POWER),
                        "name": texts["house_load"],
                    },
                    {
                        "entity": eid(SENSOR_BATTERY_SOC),
                        "name": texts["battery_soc"],
                    },
                ],
            },
            {
                "type": "statistics-graph",
                "title": texts["power_history"],
                "period": "5minute",
                "days_to_show": 1,
                "stat_types": ["mean"],
                "chart_type": "line",
                "entities": _power_series(eid, texts),
            },
            {
                "type": "statistics-graph",
                "title": texts["soc_history"],
                "period": "5minute",
                "days_to_show": 1,
                "stat_types": ["mean"],
                "chart_type": "line",
                "entities": [
                    {
                        "entity": eid(SENSOR_BATTERY_SOC),
                        "name": texts["soc_percent"],
                    },
                ],
            },
            {
                "type": "entities",
                "title": texts["device_messages"],
                # Work mode is recorded by its own sensor, so its history is
                # real. The other rows are display-only attributes: tapping
                # them used to open the grid-power history of a shared entity.
                "entities": [
                    {
                        "entity": eid(SENSOR_WORK_MODE),
                        "name": texts["work_mode"],
                    },
                    {
                        "entity": eid(SENSOR_LAST_FAULT),
                        "name": texts["last_fault"],
                    },
                    *(
                        {
                            "type": "attribute",
                            "entity": eid(SENSOR_WORK_MODE),
                            "attribute": attribute,
                            "name": texts[name_key],
                            "tap_action": {"action": "none"},
                        }
                        for attribute, name_key in (
                            ("last_reported", "last_reported"),
                            ("source", "source"),
                            ("device_sn", "serial"),
                        )
                    ),
                ],
            },
        ],
    }


def _energy_view(eid: Callable[[str], str], texts: dict[str, str]) -> dict:
    """Day and month kWh counters; each chart uses its matching period entity."""
    channel_names = (
        "solar_pv",
        "grid_import",
        "grid_export",
        "battery_charged",
        "battery_discharged",
        "home_consumption",
    )

    def rows(keys: tuple[str, ...]) -> list[dict[str, str]]:
        return [
            {
                "entity": eid(key),
                "name": texts[name]
                + (texts["month_suffix"] if key in MONTH_ENERGY_SENSORS else ""),
            }
            for key, name in zip(keys, channel_names, strict=True)
        ]

    day_counters = rows(DAY_ENERGY_SENSORS)
    month_counters = rows(MONTH_ENERGY_SENSORS)
    return {
        "title": texts["energy"],
        "path": "energy",
        "icon": "mdi:chart-timeline-variant",
        "cards": [
            {
                "type": "entities",
                "title": texts["energy_counters"],
                "entities": day_counters,
            },
            {
                "type": "custom:felicity-energy-bar-card",
                "title": texts["daily_energy"],
                "period": "day",
                "periods": 7,
                # The card shows the live counter for the current day/month
                # and the long-term statistics for finished periods.
                "entities": day_counters,
            },
            {
                "type": "custom:felicity-energy-bar-card",
                "title": texts["monthly_energy"],
                "period": "month",
                "periods": 12,
                "entities": month_counters,
            },
            {
                "type": "statistics-graph",
                "title": texts["power_balance"],
                "period": "hour",
                "days_to_show": 7,
                "stat_types": ["mean"],
                "chart_type": "line",
                "entities": _power_series(eid, texts),
            },
        ],
    }


def _diagnostics_view(eid: Callable[[str], str], texts: dict[str, str]) -> dict:
    """Read-only Open API diagnostics: device info and settings."""
    device = _device_rows(eid, texts)
    soc_limits = [
        _gauge(
            eid, SENSOR_GRID_AUTO_START_CHARGE_SOC, texts["grid_start"], maximum=100
        ),
        _gauge(eid, SENSOR_GRID_AUTO_EXIT_CHARGE_SOC, texts["grid_exit"], maximum=100),
        _gauge(eid, SENSOR_GEN_AUTO_START_CHARGE_SOC, texts["gen_start"], maximum=100),
        _gauge(eid, SENSOR_GEN_AUTO_EXIT_CHARGE_SOC, texts["gen_exit"], maximum=100),
    ]
    # The documented current range is 0-55 A (model-dependent); 60 keeps the
    # gauge readable without clipping at the documented maximum.
    currents = [
        _gauge(
            eid,
            SENSOR_BATTERY_MAX_CHARGED_CURRENT,
            texts["max_charge"],
            maximum=60,
            unit="A",
        ),
        _gauge(
            eid,
            SENSOR_BATTERY_MAX_DISCHARGE_CURRENT,
            texts["max_discharge"],
            maximum=60,
            unit="A",
        ),
    ]
    return {
        "title": texts["diagnostics"],
        "path": "diagnostics",
        "icon": "mdi:stethoscope",
        "cards": [
            {
                "type": "markdown",
                "content": texts["diagnostics_note"],
            },
            # Only shown when the diagnostics really are missing: explains the
            # most common cause instead of leaving a wall of "Unbekannt".
            _known_only(
                {
                    "type": "markdown",
                    "content": texts["diagnostics_missing"],
                },
                eid(SENSOR_COLLECTOR_SN),
                show_when="unknown",
            ),
            {"type": "entities", "title": texts["device"], "entities": device},
            {
                "type": "grid",
                "columns": 2,
                "square": False,
                "cards": soc_limits,
            },
            {
                "type": "grid",
                "columns": 2,
                "square": False,
                "cards": currents,
            },
            {
                "type": "entities",
                "title": texts["all_diagnostics"],
                "state_color": False,
                "entities": _diagnostic_rows(eid, texts),
            },
        ],
    }


def _controls_view(
    entry: ConfigEntry,
    subentry: ConfigSubentry,
    ids: dict[str, str],
    texts: dict[str, str],
    *,
    device_key: str | None = None,
    path: str = "controls",
) -> dict:
    """Writable settings, only present when the option is enabled."""
    card = {
        "type": "custom:felicity-controls-card",
        "entry_id": entry.entry_id,
        "plant_id": str(subentry.data.get("plant_id") or subentry.subentry_id),
        "strings": {
            "title": texts["settings"],
            "hint": texts["save_hint"],
            "save": texts["save"],
            "saving": texts["saving"],
            "saved": texts["saved"],
            "no_changes": texts["no_changes"],
            "failed": texts["save_failed"],
            "unavailable": texts["unavailable"],
            "unknown": texts["unknown"],
            "applied": texts["applied"],
            "not_applied": texts["not_applied"],
            "reading_back": texts["reading_back"],
            "missing": texts["controls_missing"],
        },
        "labels": {
            "operated_mode": texts["operating_mode"],
            "grid_auto_start_charge_soc": texts["grid_start_soc"],
            "grid_auto_exit_charge_soc": texts["grid_exit_soc"],
            "gen_auto_start_charge_soc": texts["gen_start_soc"],
            "gen_auto_exit_charge_soc": texts["gen_exit_soc"],
            "battery_max_charged_current": texts["max_charge"],
            "battery_max_discharge_current": texts["max_discharge"],
        },
        "entities": {
            key.removeprefix("select_").removeprefix("number_"): ids[key]
            for key in _CONTROL_ENTITY_KEYS
            if key in ids
        },
    }
    if device_key is not None:
        card["device_key"] = device_key
    return {
        "title": texts["controls"],
        "path": path,
        "icon": "mdi:tune-variant",
        "cards": [
            {
                "type": "markdown",
                "content": texts["controls_note"],
            },
            card,
        ],
    }


def _plant_subentries(entry: ConfigEntry) -> list[ConfigSubentry]:
    """Return the plant subentries of an entry."""
    return [
        subentry
        for subentry in entry.subentries.values()
        if subentry.subentry_type == SUBENTRY_PLANT
    ]


def _hub_url_path(entry: ConfigEntry) -> str:
    """URL path of the legacy aggregated dashboard, kept for cleanup."""
    return f"{DOMAIN}-hub-{entry.entry_id[:8].lower()}"


def _dashboard_item(entry: ConfigEntry, subentry: ConfigSubentry) -> dict:
    """Return the dashboard metadata dict (mirrors the storage schema)."""
    return {
        "icon": "mdi:solar-power-variant",
        "title": subentry.title or entry.title,
        "url_path": _url_path(subentry),
        "require_admin": False,
        "show_in_sidebar": True,
    }


async def async_create_dashboard(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Register one Lovelace dashboard per plant subentry."""
    if not entry.options.get(CONF_CREATE_DASHBOARD, True):
        # Turning the option off must also remove an existing dashboard,
        # otherwise the setting would only affect the initial creation.
        await async_remove_dashboard(hass, entry)
        return

    async def _create_all() -> None:
        for subentry in _plant_subentries(entry):
            await _async_register_dashboard(hass, entry, subentry)
        # The aggregated "(all plants)" dashboard was removed: it showed the
        # selected inverter's (host) values instead of plant-wide values.
        # Delete an existing one from older versions on every refresh.
        await _async_remove_hub(hass, entry)

    if hass.is_running:
        await _create_all()
    else:
        # HA is still starting up — defer until fully started so that
        # the frontend panel registry is ready.
        async def _on_started(_event: Event) -> None:
            await _create_all()

        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _on_started)


def _dashboards_collection(hass: HomeAssistant) -> Any | None:
    """Return the live Lovelace ``DashboardsCollection``.

    Home Assistant keeps the collection local to the Lovelace setup; the
    websocket command handlers are the only place that still reference it. The
    handlers dict is stable core data, and both commands below are bound
    methods of the same wrapper. The collection is what persists
    ``.storage/lovelace_dashboards`` — assigning to ``lovelace.dashboards``
    alone only registers a panel for the current session.
    """
    handlers = hass.data.get("websocket_api")
    if not isinstance(handlers, dict):
        return None
    candidates = [
        handlers.get("lovelace/dashboards/list"),
        handlers.get("lovelace/dashboards/subscribe"),
        *handlers.values(),
    ]
    for entry in candidates:
        if entry is None:
            continue
        handler = entry[0] if isinstance(entry, tuple) else entry
        wrapper = getattr(handler, "__self__", None)
        collection = getattr(wrapper, "storage_collection", None)
        if (
            collection is not None
            and type(collection).__name__ == "DashboardsCollection"
        ):
            return collection
    return None


def _stored_dashboard(collection: Any, url_path: str) -> dict[str, Any] | None:
    """Return the persisted dashboard record with this URL path, if any."""
    for item in collection.data.values():
        if item.get("url_path") == url_path:
            return item
    return None


async def _async_ensure_stored_dashboard(
    lovelace: Any,
    collection: Any,
    item: dict[str, Any],
    config: dict[str, Any],
) -> None:
    """Create/update the persisted dashboard and write its config."""
    url_path = item["url_path"]
    existing = _stored_dashboard(collection, url_path)
    if existing is None:
        await collection.async_create_item(
            {
                "url_path": url_path,
                "title": item["title"],
                "icon": item.get("icon"),
                "show_in_sidebar": item.get("show_in_sidebar", True),
                "require_admin": item.get("require_admin", False),
            }
        )
    else:
        changes = {
            key: item.get(key)
            for key in ("title", "icon", "show_in_sidebar")
            if existing.get(key) != item.get(key)
        }
        if changes:
            await collection.async_update_item(existing["id"], changes)

    dashboard = lovelace.dashboards.get(url_path)
    if dashboard is None:
        _LOGGER.warning("Dashboard %s is not registered after the update", url_path)
        return
    await dashboard.async_save(config)


async def _async_remove_stored_dashboard(hass: HomeAssistant, url_path: str) -> bool:
    """Delete the persisted dashboard record; the listener cleans up the rest."""
    collection = _dashboards_collection(hass)
    if collection is None:
        return False
    item = _stored_dashboard(collection, url_path)
    if item is None:
        return False
    await collection.async_delete_item(item["id"])
    return True


async def _async_register_dashboard(
    hass: HomeAssistant, entry: ConfigEntry, subentry: ConfigSubentry
) -> None:
    """Do the actual Lovelace registration (called once HA is running)."""
    lovelace = hass.data.get(LOVELACE_DATA)
    if lovelace is None:
        _LOGGER.debug("Lovelace not available, skipping dashboard for %s", entry.title)
        return

    url_path = _url_path(subentry)
    collection = _dashboards_collection(hass)
    if collection is None:
        _LOGGER.warning(
            "Lovelace dashboards collection is unavailable; dashboard %s not created",
            url_path,
        )
        return
    try:
        await _async_ensure_stored_dashboard(
            lovelace,
            collection,
            _dashboard_item(entry, subentry),
            _dashboard_config(hass, entry, subentry),
        )
        _LOGGER.debug("Dashboard /%s stored for %s", url_path, entry.title)
    except Exception:
        _LOGGER.exception("Failed to create dashboard for %s", entry.title)


async def _async_remove_hub(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove the aggregated account dashboard, if it exists."""
    await _async_remove_stored_dashboard(hass, _hub_url_path(entry))


async def async_remove_dashboard(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Unregister the Lovelace dashboard for this config entry."""
    await _async_remove_hub(hass, entry)
    for subentry in _plant_subentries(entry):
        url_path = _url_path(subentry)
        if await _async_remove_stored_dashboard(hass, url_path):
            _LOGGER.debug("Dashboard /%s removed", url_path)


# Home Assistant renames the entity IDs when a device is renamed. The dashboard
# stores concrete entity IDs, so it has to be rewritten when that happens —
# otherwise every card points at an ID that no longer exists.
_REFRESH_DEBOUNCE = 1.0


def async_watch_entity_changes(
    hass: HomeAssistant, entry: ConfigEntry
) -> Callable[[], None]:
    """Refresh the dashboard when entities of this entry are renamed.

    Returns the unsubscribe callback, so the caller can pass it to
    ``entry.async_on_unload``.
    """
    registry = er.async_get(hass)
    pending: asyncio.Task[None] | None = None
    dirty = False

    async def _refresh() -> None:
        nonlocal pending, dirty
        while True:
            # A rename touches every entity of the device; wait until the burst
            # is over instead of saving the dashboard ten times.
            await asyncio.sleep(_REFRESH_DEBOUNCE)
            dirty = False
            # Route through the public entry point so the "create dashboard"
            # option is honoured: with the option off this removes the dashboard
            # instead of recreating it.
            await async_create_dashboard(hass, entry)
            if not dirty:
                break
        pending = None

    @callback
    def _handle(event: Event) -> None:
        nonlocal pending, dirty

        # Renames invalidate the stored entity IDs; HA marks them with
        # ``old_entity_id``. A newly created entity of this entry (e.g. the
        # registry was not complete when the dashboard was written) also needs
        # a refresh, so the cards stop pointing at a fallback ID.
        action = event.data.get("action")
        if "old_entity_id" not in event.data and action != "create":
            return
        entity_id = event.data.get("entity_id") or event.data.get("old_entity_id")
        if not entity_id:
            return
        entity = registry.async_get(entity_id)
        if entity is None or entity.config_entry_id != entry.entry_id:
            return
        if pending is not None and not pending.done():
            # A rename landed while the refresh was running: run it once more.
            dirty = True
            return
        pending = hass.async_create_task(_refresh())

    unsub = hass.bus.async_listen(EVENT_ENTITY_REGISTRY_UPDATED, _handle)

    @callback
    def _unsub() -> None:
        nonlocal pending
        if pending is not None and not pending.done():
            pending.cancel()
        pending = None
        unsub()

    return _unsub
