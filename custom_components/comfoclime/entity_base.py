"""Base entity mixin for all ComfoClime entities.

Provides shared functionality to eliminate code duplication across
sensor, switch, number, select, fan, and climate entity modules.
"""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Any

from homeassistant.helpers.device_registry import DeviceInfo
from pydantic import BaseModel

from . import DOMAIN
from .entity_helper import get_device_info_fields, get_device_uuid

if TYPE_CHECKING:
    from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

    from .models import DeviceConfig
    from .runtime_data import ComfoClimeRuntimeData

_LOGGER = logging.getLogger(__name__)

# Sentinel used to detect that a subclass does not expose a raw_value
_RAW_VALUE_UNSET = object()


class ComfoClimeBaseEntity:
    """Mixin providing common functionality for all ComfoClime entities.

    Subclasses must set ``_device`` (DeviceConfig or None) before
    ``device_info`` is accessed.  Typical usage::

        class MyEntity(ComfoClimeBaseEntity, CoordinatorEntity, SensorEntity):
            ...
    """

    _device: DeviceConfig | None
    _data_source: str = ""
    _raw_value: Any = _RAW_VALUE_UNSET

    # ------------------------------------------------------------------
    # Utility helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _camel_to_snake(name: str) -> str:
        """Convert camelCase to snake_case for Pydantic attribute access."""
        return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()

    # ------------------------------------------------------------------
    # Device info (shared across all entity types)
    # ------------------------------------------------------------------

    @property
    def device_info(self) -> DeviceInfo | None:
        """Return device information for the entity registry."""
        if not self._device:
            return None

        dev_id = get_device_uuid(self._device)
        if not dev_id or dev_id == "NULL":
            return None

        # Connected bus devices are separate products behind the ComfoClime gateway.
        runtime_data = self._runtime_data()
        main_device = runtime_data.main_device if runtime_data else None
        main_uuid = get_device_uuid(main_device) if main_device else None
        via_device_id = runtime_data.main_device_registry_id if runtime_data else None
        link: dict[str, str] = {}
        if via_device_id and main_uuid and main_uuid != dev_id:
            link["via_device_id"] = via_device_id

        # Passed to the constructor: item assignment on DeviceInfo is deprecated.
        return DeviceInfo(identifiers={(DOMAIN, dev_id)}, **get_device_info_fields(self._device), **link)

    def _runtime_data(self) -> ComfoClimeRuntimeData | None:
        """Return this entry's runtime data, or None if it cannot be resolved.

        Entities that don't set ``_attr_config_entry_id`` (e.g. climate) simply
        get no ``via_device_id`` link.
        """
        hass = getattr(self, "hass", None)
        entry_id = getattr(self, "_attr_config_entry_id", None)
        if hass is None or entry_id is None:
            return None
        entry = hass.config_entries.async_get_entry(entry_id)
        return getattr(entry, "runtime_data", None)

    # ------------------------------------------------------------------
    # Extra state attributes (shared for coordinator-backed entities)
    # ------------------------------------------------------------------

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return data source and last update time as extra state attributes."""
        coordinator = getattr(self, "coordinator", None)
        last_update = coordinator.last_update_success_time if coordinator else None
        attrs: dict[str, Any] = {
            "data_source": self._data_source,
            "last_update": last_update.isoformat() if last_update else None,
        }
        if self._raw_value is not _RAW_VALUE_UNSET:
            attrs["raw_value"] = self._raw_value
        return attrs

    # ------------------------------------------------------------------
    # Nested value extraction from Pydantic / dict data
    # ------------------------------------------------------------------

    def _extract_nested_value(self, data: Any, key_path: list[str]) -> Any:
        """Navigate nested Pydantic models / dicts using a dot-split key path.

        Args:
            data: Root data object (Pydantic BaseModel or dict).
            key_path: List of keys to traverse, e.g. ["season", "status"].

        Returns:
            The resolved value, or ``None`` if any step fails.
        """
        val = data
        for key in key_path:
            if val is None:
                return None
            if isinstance(val, BaseModel):
                snake_key = self._camel_to_snake(key)
                val = getattr(val, snake_key, None)
            elif isinstance(val, dict):
                val = val.get(key)
            else:
                return None
        return val

    # ------------------------------------------------------------------
    # Coordinator registration lifecycle
    # ------------------------------------------------------------------

    async def async_added_to_hass(self) -> None:
        """Register this entity's data needs once it is actually live.

        Doing this here rather than in ``async_setup_entry`` is what lets the
        entity registry govern API load: Home Assistant never adds a disabled
        entity, so a disabled sensor never registers and is never polled.
        """
        await super().async_added_to_hass()
        await self._async_register_data_source()

    async def async_will_remove_from_hass(self) -> None:
        """Drop this entity's data registration when it goes away."""
        await self._async_unregister_data_source()
        await super().async_will_remove_from_hass()

    async def _async_register_data_source(self) -> None:
        """Register with a batching coordinator. No-op unless overridden."""

    async def _async_unregister_data_source(self) -> None:
        """Unregister from a batching coordinator. No-op unless overridden."""

    async def _async_request_coordinator_refresh(self) -> None:
        """Ask the coordinator for fresh data after a registration change.

        ``async_request_refresh`` is debounced, so a whole platform's worth of
        entities registering during startup collapses into a single fetch.
        """
        coordinator = getattr(self, "coordinator", None)
        if coordinator is not None:
            await self._safe_refresh(coordinator, type(self).__name__)

    # ------------------------------------------------------------------
    # Safe coordinator refresh
    # ------------------------------------------------------------------

    async def _safe_refresh(self, coordinator: DataUpdateCoordinator, name: str = "") -> None:
        """Refresh a coordinator, swallowing exceptions to avoid entity crashes."""
        try:
            await coordinator.async_request_refresh()
        except Exception:
            _LOGGER.exception("Background refresh failed for %s", name)
