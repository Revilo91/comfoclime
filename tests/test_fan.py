"""Tests for ComfoClime fan entity."""

from unittest.mock import MagicMock

import pytest
from homeassistant.components.fan import FanEntityFeature

from custom_components.comfoclime.constants import FanSpeed
from custom_components.comfoclime.fan import (
    ComfoClimeFan,
    async_setup_entry,
)
from custom_components.comfoclime.models import DashboardData


class TestComfoClimeFan:
    """Test ComfoClimeFan class."""

    def test_fan_initialization(self, mock_hass, mock_coordinator, mock_api, mock_device, mock_config_entry):
        """Test fan entity initialization."""
        fan = ComfoClimeFan(
            hass=mock_hass,
            coordinator=mock_coordinator,
            api=mock_api,
            device=mock_device,
            entry=mock_config_entry,
        )

        assert fan._attr_unique_id == "test_entry_id_fan_speed"
        assert fan._attr_translation_key == "fan_speed"
        assert fan._attr_speed_count == 3
        assert fan._current_speed == FanSpeed.AWAY

    def test_fan_is_on_when_speed_positive(self, mock_hass, mock_coordinator, mock_api, mock_device, mock_config_entry):
        """Test fan is_on property when speed is positive."""
        fan = ComfoClimeFan(
            hass=mock_hass,
            coordinator=mock_coordinator,
            api=mock_api,
            device=mock_device,
            entry=mock_config_entry,
        )

        fan._current_speed = 2

        assert fan.is_on is True

    def test_fan_is_on_in_away_preset_when_speed_zero(
        self, mock_hass, mock_coordinator, mock_api, mock_device, mock_config_entry
    ):
        """Level 0 is 'away' on the ComfoAir Q: the fans keep running, so it is not 'off'."""
        fan = ComfoClimeFan(
            hass=mock_hass,
            coordinator=mock_coordinator,
            api=mock_api,
            device=mock_device,
            entry=mock_config_entry,
        )

        fan._current_speed = FanSpeed.AWAY

        assert fan.is_on is True
        assert fan.preset_mode == "away"
        assert fan.percentage == 0

    @pytest.mark.parametrize("speed", [FanSpeed.LOW, FanSpeed.MEDIUM, FanSpeed.HIGH])
    def test_fan_has_no_preset_on_levels_1_to_3(
        self, speed, mock_hass, mock_coordinator, mock_api, mock_device, mock_config_entry
    ):
        """Only level 0 is a preset; the regular levels are plain percentages."""
        fan = ComfoClimeFan(
            hass=mock_hass,
            coordinator=mock_coordinator,
            api=mock_api,
            device=mock_device,
            entry=mock_config_entry,
        )

        fan._current_speed = speed

        assert fan.preset_mode is None
        assert fan.is_on is True

    def test_fan_features_offer_preset_and_turn_on_but_not_turn_off(
        self, mock_hass, mock_coordinator, mock_api, mock_device, mock_config_entry
    ):
        """There is no real 'off', so TURN_OFF must not be offered."""
        fan = ComfoClimeFan(
            hass=mock_hass,
            coordinator=mock_coordinator,
            api=mock_api,
            device=mock_device,
            entry=mock_config_entry,
        )

        features = fan.supported_features

        assert FanEntityFeature.SET_SPEED in features
        assert FanEntityFeature.PRESET_MODE in features
        assert FanEntityFeature.TURN_ON in features
        assert FanEntityFeature.TURN_OFF not in features
        assert fan.preset_modes == ["away"]

    @pytest.mark.parametrize(
        "speed,expected_percentage",
        [
            (FanSpeed.AWAY, 0),
            (FanSpeed.LOW, 33),
            (FanSpeed.MEDIUM, 66),
            (FanSpeed.HIGH, 100),
        ],
        ids=["speed_0", "speed_1", "speed_2", "speed_3"],
    )
    def test_fan_percentage_calculation(
        self,
        speed,
        expected_percentage,
        mock_hass,
        mock_coordinator,
        mock_api,
        mock_device,
        mock_config_entry,
    ):
        """Test fan percentage calculation for various speeds."""
        fan = ComfoClimeFan(
            hass=mock_hass,
            coordinator=mock_coordinator,
            api=mock_api,
            device=mock_device,
            entry=mock_config_entry,
        )

        fan._current_speed = speed
        assert fan.percentage == expected_percentage

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "percentage,expected_step",
        [
            (0, 0),
            (33, 1),
            (50, 2),  # Rounds to nearest
            (66, 2),
            (100, 3),
        ],
        ids=["0%", "33%", "50%", "66%", "100%"],
    )
    async def test_fan_percentage_to_step_conversion(
        self,
        percentage,
        expected_step,
        mock_hass,
        mock_coordinator,
        mock_api,
        mock_device,
        mock_config_entry,
    ):
        """Test percentage to step conversion for various inputs."""
        mock_hass.add_job = MagicMock()

        fan = ComfoClimeFan(
            hass=mock_hass,
            coordinator=mock_coordinator,
            api=mock_api,
            device=mock_device,
            entry=mock_config_entry,
        )
        fan.hass = mock_hass
        fan.async_write_ha_state = MagicMock()

        await fan.async_set_percentage(percentage)

        # Verify API was called with correct step
        calls = mock_api.get_calls("async_update_dashboard")
        assert len(calls) == 1
        _, kwargs = calls[0]
        assert kwargs["fan_speed"] == expected_step
        assert fan._current_speed == expected_step

    @pytest.mark.asyncio
    async def test_fan_set_percentage_edge_cases(
        self, mock_hass, mock_coordinator, mock_api, mock_device, mock_config_entry
    ):
        """Test setting fan percentage at edge cases."""
        mock_hass.add_job = MagicMock()

        fan = ComfoClimeFan(
            hass=mock_hass,
            coordinator=mock_coordinator,
            api=mock_api,
            device=mock_device,
            entry=mock_config_entry,
        )
        fan.hass = mock_hass
        fan.async_write_ha_state = MagicMock()

        # Test setting speed and clearing call history
        await fan.async_set_percentage(0)
        assert fan._current_speed == 0
        mock_api._call_history.clear()  # Clear for next test

        # Test another value
        await fan.async_set_percentage(40)
        calls = mock_api.get_calls("async_update_dashboard")
        assert len(calls) == 1
        _, kwargs = calls[0]
        assert kwargs["fan_speed"] in [1, 2]  # 40/33 ≈ 1.2, could round to 1 or 2

    @pytest.mark.asyncio
    async def test_fan_set_preset_mode_away_writes_speed_zero(
        self, mock_hass, mock_coordinator, mock_api, mock_device, mock_config_entry
    ):
        """set_preset_mode('away') writes fan_speed 0."""
        mock_hass.add_job = MagicMock()
        fan = ComfoClimeFan(
            hass=mock_hass,
            coordinator=mock_coordinator,
            api=mock_api,
            device=mock_device,
            entry=mock_config_entry,
        )
        fan.hass = mock_hass
        fan.async_write_ha_state = MagicMock()
        fan._current_speed = FanSpeed.HIGH

        await fan.async_set_preset_mode("away")

        calls = mock_api.get_calls("async_update_dashboard")
        assert len(calls) == 1
        assert calls[0][1]["fan_speed"] == 0
        assert fan.preset_mode == "away"

    @pytest.mark.asyncio
    async def test_fan_turn_on_from_away_selects_level_1(
        self, mock_hass, mock_coordinator, mock_api, mock_device, mock_config_entry
    ):
        """turn_on without arguments leaves 'away' and starts at level 1."""
        mock_hass.add_job = MagicMock()
        fan = ComfoClimeFan(
            hass=mock_hass,
            coordinator=mock_coordinator,
            api=mock_api,
            device=mock_device,
            entry=mock_config_entry,
        )
        fan.hass = mock_hass
        fan.async_write_ha_state = MagicMock()
        fan._current_speed = FanSpeed.AWAY

        await fan.async_turn_on()

        calls = mock_api.get_calls("async_update_dashboard")
        assert len(calls) == 1
        assert calls[0][1]["fan_speed"] == 1

    @pytest.mark.asyncio
    async def test_fan_turn_on_keeps_running_level(
        self, mock_hass, mock_coordinator, mock_api, mock_device, mock_config_entry
    ):
        """turn_on without arguments must not change a level that is already running."""
        mock_hass.add_job = MagicMock()
        fan = ComfoClimeFan(
            hass=mock_hass,
            coordinator=mock_coordinator,
            api=mock_api,
            device=mock_device,
            entry=mock_config_entry,
        )
        fan.hass = mock_hass
        fan.async_write_ha_state = MagicMock()
        fan._current_speed = FanSpeed.HIGH

        await fan.async_turn_on()

        assert mock_api.get_calls("async_update_dashboard") == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "kwargs,expected_step",
        [({"percentage": 66}, 2), ({"percentage": 0}, 0), ({"preset_mode": "away"}, 0)],
        ids=["percentage", "percentage_0_is_away", "preset_away"],
    )
    async def test_fan_turn_on_with_arguments(
        self, kwargs, expected_step, mock_hass, mock_coordinator, mock_api, mock_device, mock_config_entry
    ):
        """turn_on honours percentage and preset_mode; percentage 0 means 'away'."""
        mock_hass.add_job = MagicMock()
        fan = ComfoClimeFan(
            hass=mock_hass,
            coordinator=mock_coordinator,
            api=mock_api,
            device=mock_device,
            entry=mock_config_entry,
        )
        fan.hass = mock_hass
        fan.async_write_ha_state = MagicMock()

        await fan.async_turn_on(**kwargs)

        calls = mock_api.get_calls("async_update_dashboard")
        assert len(calls) == 1
        assert calls[0][1]["fan_speed"] == expected_step

    def test_fan_coordinator_update_zero_is_away_and_available(
        self, mock_hass, mock_coordinator, mock_api, mock_device, mock_config_entry
    ):
        """A device reporting fanSpeed 0 is available, on, and in preset 'away'."""
        mock_coordinator.data = DashboardData(fan_speed=0)
        fan = ComfoClimeFan(
            hass=mock_hass,
            coordinator=mock_coordinator,
            api=mock_api,
            device=mock_device,
            entry=mock_config_entry,
        )
        fan.hass = mock_hass
        fan.async_write_ha_state = MagicMock()

        fan._handle_coordinator_update()

        assert fan.available is True
        assert fan.is_on is True
        assert fan.preset_mode == "away"

    def test_fan_coordinator_update(self, mock_hass, mock_coordinator, mock_api, mock_device, mock_config_entry):
        """Test fan coordinator update."""
        mock_coordinator.data = DashboardData(fan_speed=3)

        fan = ComfoClimeFan(
            hass=mock_hass,
            coordinator=mock_coordinator,
            api=mock_api,
            device=mock_device,
            entry=mock_config_entry,
        )
        fan.hass = mock_hass
        fan.async_write_ha_state = MagicMock()

        fan._handle_coordinator_update()

        assert fan._current_speed == 3

    def test_fan_coordinator_update_string_value(
        self, mock_hass, mock_coordinator, mock_api, mock_device, mock_config_entry
    ):
        """Test fan coordinator update with string value."""
        mock_coordinator.data = DashboardData(fan_speed=2)

        fan = ComfoClimeFan(
            hass=mock_hass,
            coordinator=mock_coordinator,
            api=mock_api,
            device=mock_device,
            entry=mock_config_entry,
        )
        fan.hass = mock_hass
        fan.async_write_ha_state = MagicMock()

        fan._handle_coordinator_update()

        assert fan._current_speed == 2

    @pytest.mark.parametrize("bad_data", [{"fanSpeed": "abc"}, {"fanSpeed": None}, {"fanSpeed": 9}])
    def test_fan_unreadable_speed_is_unavailable_not_off(
        self, bad_data, mock_hass, mock_coordinator, mock_api, mock_device, mock_config_entry
    ):
        """An unreadable or unknown fan speed must not be reported as 'off'."""
        mock_coordinator.data = bad_data
        fan = ComfoClimeFan(
            hass=mock_hass,
            coordinator=mock_coordinator,
            api=mock_api,
            device=mock_device,
            entry=mock_config_entry,
        )
        fan.hass = mock_hass
        fan.async_write_ha_state = MagicMock()

        fan._handle_coordinator_update()

        assert fan.available is False

    def test_fan_becomes_available_again_after_valid_update(
        self, mock_hass, mock_coordinator, mock_api, mock_device, mock_config_entry
    ):
        """A valid update after a read error restores availability."""
        mock_coordinator.data = {"fanSpeed": "abc"}
        fan = ComfoClimeFan(
            hass=mock_hass,
            coordinator=mock_coordinator,
            api=mock_api,
            device=mock_device,
            entry=mock_config_entry,
        )
        fan.hass = mock_hass
        fan.async_write_ha_state = MagicMock()
        fan._handle_coordinator_update()

        mock_coordinator.data = DashboardData(fan_speed=1)
        fan._handle_coordinator_update()

        assert fan.available is True
        assert fan._current_speed == 1

    def test_fan_device_info(self, mock_hass, mock_coordinator, mock_api, mock_device, mock_config_entry):
        """Test fan device info."""
        fan = ComfoClimeFan(
            hass=mock_hass,
            coordinator=mock_coordinator,
            api=mock_api,
            device=mock_device,
            entry=mock_config_entry,
        )

        device_info = fan.device_info

        assert device_info is not None
        assert ("comfoclime", "test-device-uuid") in device_info["identifiers"]
        assert device_info["name"] == "ComfoClime Test"
        assert device_info["manufacturer"] == "Zehnder"


@pytest.mark.asyncio
async def test_async_setup_entry(
    mock_hass, mock_config_entry, mock_coordinator, mock_device, mock_api, make_runtime_data
):
    """Test async_setup_entry for fan entity."""
    # Setup mock data
    mock_config_entry.runtime_data = make_runtime_data(
        api=mock_api, coordinator=mock_coordinator, devices=[mock_device], main_device=mock_device
    )

    async_add_entities = MagicMock()

    await async_setup_entry(mock_hass, mock_config_entry, async_add_entities)

    # Verify entity was added
    assert async_add_entities.called


@pytest.mark.asyncio
async def test_async_setup_entry_no_main_device(
    mock_hass, mock_config_entry, mock_api, mock_coordinator, make_runtime_data
):
    """Test async_setup_entry when no main device exists."""
    # Setup mock data without main device
    mock_config_entry.runtime_data = make_runtime_data(
        api=mock_api, coordinator=mock_coordinator, devices=[], main_device=None
    )

    async_add_entities = MagicMock()

    await async_setup_entry(mock_hass, mock_config_entry, async_add_entities)

    # Verify entities were not added
    assert not async_add_entities.called


@pytest.mark.asyncio
async def test_async_setup_entry_without_main_device(
    mock_hass, mock_config_entry, mock_api, mock_coordinator, mock_device, make_runtime_data
):
    """Without a ComfoClime on the bus there is no fan to expose.

    Options no longer gate entity creation; the entity registry does. The one
    remaining reason to skip setup is that no main device was discovered.
    """
    mock_config_entry.options = {}
    mock_config_entry.runtime_data = make_runtime_data(
        api=mock_api, coordinator=mock_coordinator, devices=[mock_device], main_device=None
    )

    async_add_entities = MagicMock()

    await async_setup_entry(mock_hass, mock_config_entry, async_add_entities)

    assert not async_add_entities.called
