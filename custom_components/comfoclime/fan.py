"""ComfoClime Fan Platform.

This module provides the Home Assistant fan entity for ComfoClime
integration. The fan entity controls the ventilation fan speed
independently of the climate entity.

The fan entity supports:
    - Speed control with 3 discrete levels (low, medium, high)
    - Percentage-based speed control (33%, 66%, 100%)
    - Preset "away" for level 0 (the ventilation keeps running at reduced
      airflow, so there is no real "off" and TURN_OFF is not offered)

The fan speed directly controls the ComfoClime device's ventilation
fan, which is also accessible through the climate entity's fan_mode
attribute.

Example:
    >>> # In Home Assistant
    >>> fan.turn_on(entity_id="fan.comfoclime_fan_speed")
    >>> fan.set_percentage(entity_id="fan.comfoclime_fan_speed", percentage=66)
    >>> fan.set_preset_mode(entity_id="fan.comfoclime_fan_speed", preset_mode="away")

Note:
    The fan entity and climate entity share the same underlying fan
    speed control. Changing the fan speed in one will be reflected
    in the other after the next coordinator update.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import aiohttp
from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from pydantic import BaseModel

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from .comfoclime_api import ComfoClimeAPI
    from .coordinator import ComfoClimeDashboardCoordinator
    from .runtime_data import ComfoClimeConfigEntry

from .constants import DOMAIN, FAN_AWAY, FanSpeed
from .entity_base import ComfoClimeBaseEntity
from .models import DashboardUpdate, DeviceConfig

_LOGGER = logging.getLogger(__name__)

# One command at a time: the single device behind the API enforces a write cooldown.
PARALLEL_UPDATES = 1


class ComfoClimeFan(ComfoClimeBaseEntity, CoordinatorEntity, FanEntity):
    """ComfoClime Fan entity for ventilation fan speed control."""

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: ComfoClimeDashboardCoordinator,
        api: ComfoClimeAPI,
        device: DeviceConfig,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self._hass = hass
        self._api = api
        self._device = device
        self._entry = entry
        self._current_speed = FanSpeed.AWAY
        self._speed_unreadable = False

        self._attr_has_entity_name = True
        self._attr_translation_key = "fan_speed"
        self._attr_unique_id = f"{entry.entry_id}_fan_speed"
        self._attr_config_entry_id = entry.entry_id

        # No TURN_OFF: level 0 is "away", the fans never stop.
        self._attr_supported_features = (
            FanEntityFeature.SET_SPEED | FanEntityFeature.PRESET_MODE | FanEntityFeature.TURN_ON
        )
        self._attr_preset_modes = [FAN_AWAY]
        self._attr_speed_count = 3
        self._attr_percentage_step = 100 // (self._attr_speed_count)

    @property
    def available(self) -> bool:
        # An unreadable speed must not show as "off": that would hide a real fault.
        return super().available and not self._speed_unreadable

    @property
    def is_on(self) -> bool:
        # Level 0 ("away") still ventilates, so the fan is always on.
        return True

    @property
    def percentage(self) -> int | None:
        return self._current_speed.to_percentage()

    @property
    def preset_mode(self) -> str | None:
        return FAN_AWAY if self._current_speed == FanSpeed.AWAY else None

    async def async_set_percentage(self, percentage: int) -> None:
        """Set the fan speed by percentage (0 selects the "away" level)."""
        await self._async_set_speed(FanSpeed.from_percentage(percentage))

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set the preset; HA has already validated it against preset_modes."""
        await self._async_set_speed(FanSpeed.AWAY)

    async def async_turn_on(
        self,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Turn on: honour preset/percentage, else leave "away" for level 1."""
        if preset_mode is not None:
            await self.async_set_preset_mode(preset_mode)
        elif percentage is not None:
            await self.async_set_percentage(percentage)
        elif self._current_speed == FanSpeed.AWAY:
            await self._async_set_speed(FanSpeed.LOW)

    async def _async_set_speed(self, fan_speed: FanSpeed) -> None:
        try:
            update = DashboardUpdate(fan_speed=fan_speed)
            await self._api.async_update_dashboard(update)
            self._current_speed = fan_speed
            self.async_write_ha_state()

            self._hass.async_create_task(self._safe_refresh(self.coordinator, "fan"))
        except (TimeoutError, aiohttp.ClientError) as err:
            _LOGGER.exception("Error setting fan speed")
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="fan_speed_failed",
                translation_placeholders={"error": str(err)},
            ) from err

    def _handle_coordinator_update(self) -> None:
        try:
            data = self.coordinator.data
            speed = getattr(data, "fan_speed", 0) if isinstance(data, BaseModel) else data.get("fanSpeed", 0)
            speed_int = int(speed)
            if speed_int in FanSpeed._value2member_map_:
                self._current_speed = FanSpeed(speed_int)
                self._speed_unreadable = False
            else:
                _LOGGER.warning("Unknown fan speed %s in dashboard data", speed_int)
                self._speed_unreadable = True
        except (KeyError, TypeError, ValueError) as e:
            _LOGGER.warning("Error fetching fan speed from dashboard: %s", e)
            self._speed_unreadable = True
        self.async_write_ha_state()


async def async_setup_entry(
    hass: HomeAssistant, entry: ComfoClimeConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up ComfoClime fan entity from a config entry.

    Creates the fan entity for controlling the ComfoClime ventilation
    fan speed. The fan entity provides percentage-based speed control
    with 3 discrete levels plus the "away" preset for level 0.

    Args:
        hass: Home Assistant instance
        entry: Config entry for this integration
        async_add_entities: Callback to add entities

    Note:
        Only one fan entity is created per integration instance.
    """
    data = entry.runtime_data
    if not data.main_device:
        _LOGGER.warning("No main device with modelTypeId 20 found")
        return

    # Note: Coordinator first refresh is already done in __init__.py
    # We don't need to await it here to avoid blocking fan setup
    fan_entity = ComfoClimeFan(hass, data.coordinator, data.api, data.main_device, entry)
    async_add_entities([fan_entity], True)
