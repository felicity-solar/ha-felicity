"""Operating mode of a Felicity device as a writable select (opt-in).

The meaning of ``operatedMode`` depends on the model. The device itself
answers it in ``deviceSetting/params`` (``operatedMode.rang`` is an enum
spelling such as ``"0:Selling First 1:Zero Export To Grid Port …"``); that is
the primary source. When the endpoint has no answer, the confirmed family
profile in ``families.py`` is the fallback. Without either, no select is
created — a guessed label would set a different strategy — and a repair issue
names model and serial so a profile can be added.

The vendor confirmed on 2026-11-11 that ``operatedMode`` is the only setting
they support for changing the strategy.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api_cloud import FelicityError
from .const import (
    CONF_ENABLE_CONTROLS,
    DOMAIN,
    ISSUE_UNKNOWN_DEVICE_FAMILY,
    SELECT_OPERATED_MODE,
)
from .controls import FelicityWriteError
from .coordinator import FelicityDataUpdateCoordinator
from .entity import (
    device_info_for,
    iter_device_targets,
    ref_for_coordinator,
    remove_control_entities,
    schedule_read_back,
)
from .families import resolve_device_family

_LOGGER = logging.getLogger(__name__)


def unknown_family_issue_id(subentry_id: str) -> str:
    """Stable repair-issue id per plant subentry."""
    return f"{ISSUE_UNKNOWN_DEVICE_FAMILY}_{subentry_id}"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add the mode select when labels exist for this device."""
    if not entry.options.get(CONF_ENABLE_CONTROLS, True):
        remove_control_entities(hass, entry)
        return
    runtime = entry.runtime_data
    for subentry, coordinator in iter_device_targets(entry):
        ref = ref_for_coordinator(coordinator)
        if ref is not None and ref.is_modbus:
            if not runtime.writes.supports_writes_for(ref):
                continue
            labels: Mapping[int, str] = runtime.writes.settings_for_ref(ref).mode_labels
            model = (
                coordinator.data.device_model if coordinator.data is not None else None
            )
        else:
            data = coordinator.data
            model = data.device_model if data is not None else None
            device_sn = (data.device_sn if data is not None else None) or (
                coordinator.device_sn
            )
            labels = {}
            if device_sn:
                try:
                    settings = await runtime.writes.async_get_settings(
                        coordinator.plant_id, device_sn
                    )
                    labels = settings.mode_labels
                except FelicityError:
                    labels = {}
            family = resolve_device_family(model)
            if not labels and family is not None:
                labels = family.mode_labels
        if not labels:
            # Rule 3.6.3: without device-reported labels or a confirmed profile
            # there is no select, and the device is reported instead of guessed.
            _report_unknown_family(hass, subentry, coordinator, model)
            # The other control entities are model-independent and stay.
            continue
        ir.async_delete_issue(
            hass, DOMAIN, unknown_family_issue_id(subentry.subentry_id)
        )
        async_add_entities(
            (FelicityOperatedModeSelect(coordinator, entry, subentry, dict(labels)),),
            config_subentry_id=subentry.subentry_id,
        )


def _report_unknown_family(
    hass: HomeAssistant,
    subentry: ConfigSubentry,
    coordinator: FelicityDataUpdateCoordinator,
    model: str | None,
) -> None:
    """Tell the user (and us) that this model has no confirmed label set."""
    device_sn = (coordinator.data.device_sn if coordinator.data else None) or (
        subentry.data.get("device_sn")
    )
    _LOGGER.warning(
        "No operating-mode labels for model %s (serial %s): neither the device "
        "params, a confirmed device family nor a verified Modbus profile "
        "answers; the mode select stays disabled until it is added",
        model or "unknown",
        device_sn or "unknown",
    )
    ir.async_create_issue(
        hass,
        DOMAIN,
        unknown_family_issue_id(subentry.subentry_id),
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_UNKNOWN_DEVICE_FAMILY,
        translation_placeholders={
            "model": model or "unknown",
            "device_sn": str(device_sn or "unknown"),
        },
    )


class FelicityOperatedModeSelect(
    CoordinatorEntity[FelicityDataUpdateCoordinator], SelectEntity
):
    """The configured strategy (``operatedMode``) of one device."""

    _attr_has_entity_name = True
    _attr_translation_key = SELECT_OPERATED_MODE
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:cog-transfer"

    def __init__(
        self,
        coordinator: FelicityDataUpdateCoordinator,
        entry: ConfigEntry,
        subentry: ConfigSubentry,
        labels: Mapping[int, str],
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._subentry = subentry
        self._labels = dict(labels)
        self._attr_unique_id = f"{subentry.subentry_id}_select_operated_mode"

    def _label(self, mode: int | None) -> str | None:
        """Return the label of a mode code, keeping unknown codes visible."""
        if mode is None:
            return None
        return self._labels.get(mode, str(mode))

    @property
    def options(self) -> list[str]:
        """Offer the labels this device reports, plus an unknown code."""
        options = list(self._labels.values())
        current = self.current_option
        if current is not None and current not in options:
            options.append(current)
        return options

    @property
    def current_option(self) -> str | None:
        """Return the label of the last reported mode."""
        if self.coordinator.data is None:
            return None
        return self._label(self.coordinator.data.operated_mode)

    @property
    def extra_state_attributes(self) -> dict[str, dict[str, int]]:
        """Expose the label-to-code map for the dashboard Save form."""
        return {"mode_codes": {label: code for code, label in self._labels.items()}}

    async def async_select_option(self, option: str) -> None:
        """Write the selected mode; the coordinator reads the result back."""
        writes = self._entry.runtime_data.writes
        ref = ref_for_coordinator(self.coordinator)
        try:
            if ref is not None and ref.is_modbus:
                # The router validates the label against the verified profile.
                await writes.async_write_mode_for(option, ref=ref)
            else:
                label_to_code = {label: code for code, label in self._labels.items()}
                mode = label_to_code.get(option)
                if mode is None:
                    raise HomeAssistantError(f"Unknown operating mode {option!r}")
                data = self.coordinator.data
                device_sn = (data.device_sn if data is not None else None) or (
                    self.coordinator.device_sn
                )
                if not device_sn:
                    raise HomeAssistantError("The device serial is not known yet")
                await writes.async_write_mode(
                    mode,
                    plant_id=self.coordinator.plant_id,
                    device_sn=device_sn,
                )
        except FelicityWriteError as err:
            raise HomeAssistantError(str(err)) from err
        except FelicityError as err:
            raise HomeAssistantError(f"The device rejected the write: {err}") from err
        schedule_read_back(self.hass, self.coordinator)

    @property
    def device_info(self) -> DeviceInfo:
        """Group the setting under the device it belongs to."""
        return device_info_for(self._entry, self._subentry, self.coordinator)
