'''
Climate entity module for Max Thermostats
'''

from typing import Any, Mapping
import copy
import logging
import math

from homeassistant.components.climate import (
    ClimateEntity
)

from homeassistant.components.climate.const import (
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
    ATTR_HVAC_MODE,
    PRESET_AWAY,
    PRESET_BOOST,
    PRESET_NONE,
)

from homeassistant.const import (
    UnitOfTemperature,
    ATTR_TEMPERATURE,
    CONF_DEVICES,
    CONF_NAME,
    CONF_TYPE,
)

from homeassistant.core import HomeAssistant, callback

from homeassistant.config_entries import ConfigEntry

from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.exceptions import HomeAssistantError

from ._vendor._const import (
    ATTR_DEVICE_ID,
    ATTR_MODE,
    ATTR_VALVE_POSITION,
    HEATING_THERMOSTAT
)

from ._vendor import (
    ATTR_DESIRED_TEMPERATURE,
    ATTR_MEASURED_TEMPERATURE,
    MODE_AUTO,
    MODE_BOOST,
    MODE_MANUAL,
    MODE_TEMPORARY,
    MIN_TEMPERATURE as OFF_TEMPERATURE,
)

from custom_components.maxcul import (
    DOMAIN,
    SIGNAL_THERMOSTAT_UPDATE,
    MaxCulConnection
)

from custom_components.maxcul.const import (
    MIN_TEMPERATURE,
    MAX_TEMPERATURE,
    DEFAULT_TEMPERATURE
)

LOGGER = logging.getLogger(__name__)


class MaxThermostat(ClimateEntity, RestoreEntity):
    ''' Climate entity class for Max Thermostats '''

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        connection: MaxCulConnection,
        device_id: str,
        name: str,
        device_type: str = HEATING_THERMOSTAT
    ):
        self._hass = hass
        self._config_entry = config_entry

        self._name = name
        self._device_id = device_id
        self._connection = connection

        self._current_temperature: float or None = None
        self._target_temperature: float or None = None
        self._valve_position: int or None = None

        self._desired_target_temperature: float or None = None

        # auto manual temporary boost
        self._mode = MODE_MANUAL
        self._target_temperature = DEFAULT_TEMPERATURE
        self._state_source = "initial_default"
        self._attr_assumed_state = True

        self._desired_mode = None

        self._connection.add_paired_device(self.sender_id)

        new_data = copy.deepcopy(dict(config_entry.data))
        new_data[CONF_DEVICES][device_id] = {
            CONF_NAME: name,
            CONF_TYPE: device_type
        }

        hass.config_entries.async_update_entry(config_entry, data=new_data)

    @property
    def device_info(self) -> DeviceInfo:
        return {
            "identifiers": {
                (DOMAIN, self._device_id)
            },
            "name": self.name,
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        previous = await self.async_get_last_state()
        if previous is not None:
            restored_mode = self._hvac_mode_to_mode(previous.state)
            restored_temperature = previous.attributes.get(ATTR_TEMPERATURE)
            valid_temperature = (
                isinstance(restored_temperature, (int, float))
                and not isinstance(restored_temperature, bool)
                and math.isfinite(restored_temperature)
                and OFF_TEMPERATURE <= restored_temperature <= self.max_temp
            )
            if restored_mode is not None:
                self._mode = restored_mode
                if previous.state == HVACMode.OFF:
                    self._target_temperature = OFF_TEMPERATURE
                elif valid_temperature:
                    self._target_temperature = float(restored_temperature)
                preset = previous.attributes.get("preset_mode")
                if previous.state != HVACMode.OFF:
                    if preset == PRESET_BOOST:
                        self._mode = MODE_BOOST
                    elif preset == PRESET_AWAY:
                        self._mode = MODE_TEMPORARY
                self._state_source = "restored"
        # Restored settings are not commands and do not imply fresh measurements.
        LOGGER.info("MAX startup state for %s: source=%s target=%s mode=%s; awaiting device confirmation",
                    self.name, self._state_source, self._target_temperature, self._mode)
        @callback
        def update(payload):
            device_id = payload.get(ATTR_DEVICE_ID)
            if device_id != self.sender_id:
                return

            current_temperature = payload.get(ATTR_MEASURED_TEMPERATURE)
            target_temperature = payload.get(ATTR_DESIRED_TEMPERATURE)
            valve_position = payload.get(ATTR_VALVE_POSITION)
            mode = payload.get(ATTR_MODE)

            LOGGER.debug(
                'Received update of %s (%x): current_temperature: %s, target_temperature: %s, valve_position: %s, mode: %s',
                self.name,
                self.sender_id,
                current_temperature,
                target_temperature,
                valve_position,
                mode
            )

            if current_temperature is not None:
                self._current_temperature = current_temperature

            if target_temperature is not None:
                self._target_temperature = target_temperature

            if valve_position is not None:
                self._valve_position = valve_position

            if mode is not None:
                self._mode = mode

            if target_temperature is not None or mode is not None:
                self._desired_target_temperature = None
                self._desired_mode = None
                self._state_source = "received"
                self._attr_assumed_state = False

            self.async_schedule_update_ha_state()

        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_THERMOSTAT_UPDATE, update)
        )

    @property
    def name(self) -> str:
        return self._name

    @property
    def unique_id(self) -> str:
        return self._device_id

    @property
    def sender_id(self) -> int:
        ''' Return the RF address of the device '''
        return int(self._device_id)

    @property
    def should_poll(self) -> bool:
        return False

    @property
    def supported_features(self) -> int:
        return ClimateEntityFeature.PRESET_MODE | ClimateEntityFeature.TARGET_TEMPERATURE

    @property
    def min_temp(self) -> float:
        return MIN_TEMPERATURE

    @property
    def max_temp(self) -> float:
        return MAX_TEMPERATURE

    @property
    def temperature_unit(self) -> str:
        return UnitOfTemperature.CELSIUS

    @property
    def current_temperature(self) -> float or None:
        return self._current_temperature

    @property
    def target_temperature(self) -> float or None:
        target_temperature = self._desired_target_temperature if self._desired_target_temperature is not None else self._target_temperature

        if (
            target_temperature is None or
            target_temperature < self.min_temp or
            target_temperature > self.max_temp
        ):
            return None

        return target_temperature

    @property
    def target_temperature_step(self) -> float:
        return 0.5

    @property
    def preset_mode(self) -> str or None:
        mode = self._desired_mode or self._mode
        if mode == MODE_BOOST:
            return PRESET_BOOST
        if mode == MODE_TEMPORARY:
            return PRESET_AWAY

        if not self._target_temperature:
            return PRESET_NONE

        return PRESET_NONE

    @property
    def preset_modes(self) -> list[str] or None:
        return [
            PRESET_NONE,
            PRESET_AWAY,
            PRESET_BOOST
        ]

    @property
    def hvac_action(self) -> str | None:
        if self._valve_position is None or self._attr_assumed_state:
            return None
        if self._valve_position is not None and self._valve_position > 0:
            return HVACAction.HEATING

        return (
            HVACAction.OFF if self.hvac_mode == HVACMode.OFF else HVACAction.IDLE
        )

    @property
    def hvac_mode(self) -> str:
        mode = self._desired_mode or self._mode
        temperature = self._desired_target_temperature if self._desired_target_temperature is not None else self._target_temperature
        if mode == MODE_MANUAL and temperature == OFF_TEMPERATURE:
            return HVACMode.OFF
        else:
            return self._mode_to_hvac_mode(mode)

    @property
    def hvac_modes(self) -> list[str]:
        return [
            HVACMode.OFF,
            HVACMode.AUTO,
            HVACMode.HEAT
        ]

    @property
    def extra_state_attributes(self) -> Mapping[str, Any]:
        return {
            ATTR_VALVE_POSITION: self._valve_position,
            "state_source": self._state_source
        }

    def set_hvac_mode(self, hvac_mode: str) -> None:
        mode = self._hvac_mode_to_mode(hvac_mode)
        if mode is None:
            raise ValueError(f"Unsupported HVAC mode: {hvac_mode}")
        temperature = self._desired_target_temperature or self._target_temperature or DEFAULT_TEMPERATURE
        if hvac_mode == HVACMode.OFF:
            temperature = OFF_TEMPERATURE
        elif hvac_mode == HVACMode.HEAT and temperature == OFF_TEMPERATURE:
            temperature = DEFAULT_TEMPERATURE
        self._send_requested(temperature, mode)

    def set_temperature(self, **kwargs) -> None:
        temperature = kwargs.get(ATTR_TEMPERATURE)
        if (not isinstance(temperature, (int, float)) or isinstance(temperature, bool)
                or not math.isfinite(temperature)
                or not self.min_temp <= temperature <= self.max_temp):
            raise ValueError("Temperature must be a finite value in the supported range")
        mode = self._desired_mode or self._mode or MODE_MANUAL
        if ATTR_HVAC_MODE in kwargs:
            mode = self._hvac_mode_to_mode(kwargs[ATTR_HVAC_MODE])
            if mode is None:
                raise ValueError("Unsupported HVAC mode")
            if kwargs[ATTR_HVAC_MODE] == HVACMode.OFF:
                temperature = OFF_TEMPERATURE
        self._send_requested(temperature, mode)

    def set_preset_mode(self, preset_mode: str) -> None:
        modes = {PRESET_NONE: MODE_MANUAL, PRESET_AWAY: MODE_TEMPORARY, PRESET_BOOST: MODE_BOOST}
        if preset_mode not in modes:
            raise ValueError(f"Unsupported preset mode: {preset_mode}")
        temperature = self._desired_target_temperature or self._target_temperature or DEFAULT_TEMPERATURE
        self._send_requested(temperature, modes[preset_mode])

    def _send_requested(self, temperature, mode):
        accepted = self._connection.set_temperature(self.sender_id, temperature, mode)
        if accepted is False:
            raise HomeAssistantError("MAX CUL communication is not running; command was not queued")
        # Queued is not delivered. Keep requested settings explicitly unconfirmed.
        self._desired_target_temperature = temperature
        self._desired_mode = mode
        self._state_source = "requested"
        self._attr_assumed_state = True
        self.schedule_update_ha_state()

    @staticmethod
    def _hvac_mode_to_mode(hvac_mode):
        return {
            HVACMode.OFF: MODE_MANUAL,
            HVACMode.AUTO: MODE_AUTO,
            HVACMode.HEAT: MODE_MANUAL
        }.get(hvac_mode)

    @staticmethod
    def _mode_to_hvac_mode(mode):
        return {
            MODE_AUTO: HVACMode.AUTO,
            MODE_MANUAL: HVACMode.HEAT,
            MODE_BOOST: HVACMode.AUTO, # ?
            MODE_TEMPORARY: HVACMode.HEAT # ? vacation, away mode
        }.get(mode)
