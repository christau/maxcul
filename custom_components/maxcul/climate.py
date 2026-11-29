'''
Climate platform module of MaxCUL integration
'''

import logging

from homeassistant.config_entries import ConfigEntry

from homeassistant.const import (
    CONF_DEVICES,
    CONF_NAME,
    CONF_TYPE
)

from homeassistant.core import (
    HomeAssistant,
    callback
)

from homeassistant.helpers.dispatcher import async_dispatcher_connect

from ._vendor._const import (
    ATTR_DEVICE_ID,
    ATTR_DEVICE_TYPE,
    ATTR_DEVICE_SERIAL,
    HEATING_THERMOSTAT,
    HEATING_THERMOSTAT_PLUS,
)

from custom_components.maxcul import (
    ATTR_CONNECTION_DEVICE_PATH,
    CONF_CONNECTIONS,
    CONF_DEVICE_PATH,
    DOMAIN,
    SIGNAL_DEVICE_PAIRED,
    SIGNAL_DEVICE_REPAIRED
)

from custom_components.maxcul.max_thermostat import MaxThermostat


LOGGER = logging.getLogger(__name__)
SUPPORTED_TYPES = (HEATING_THERMOSTAT, HEATING_THERMOSTAT_PLUS)


async def async_setup_entry(hass: HomeAssistant, config_entry: ConfigEntry, async_add_devices):
    ''' Set up the climate platform for the MaxCUL integration from a config entry. '''

    device_path = config_entry.data.get(CONF_DEVICE_PATH)
    connection = hass.data[DOMAIN][CONF_CONNECTIONS][device_path]

    devices = [
        MaxThermostat(
            hass,
            config_entry,
            connection,
            device_id,
            device[CONF_NAME],
            device_type=device[CONF_TYPE]
        )
        for device_id, device in config_entry.data.get(CONF_DEVICES).items()
        if device[CONF_TYPE] in SUPPORTED_TYPES
    ]
    known_ids = {device._device_id for device in devices}
    async_add_devices(devices)

    @callback
    def paired_callback(payload):
        connection_device_path = payload.get(ATTR_CONNECTION_DEVICE_PATH)
        if connection_device_path != device_path:
            return

        device_type = payload.get(ATTR_DEVICE_TYPE)
        LOGGER.info("MAX pairing: id=%s serial=%s type=%s",
                    payload.get(ATTR_DEVICE_ID), payload.get(ATTR_DEVICE_SERIAL), device_type)
        if device_type not in SUPPORTED_TYPES:
            LOGGER.warning("No climate entity for unsupported MAX device type %s", device_type)
            return

        device_id = str(payload.get(ATTR_DEVICE_ID))
        device_name = payload.get(ATTR_DEVICE_SERIAL)

        if device_id in known_ids:
            return

        device = MaxThermostat(hass, config_entry, connection, device_id, device_name, device_type=device_type)
        known_ids.add(device_id)
        async_add_devices([device])
        LOGGER.info("MAX climate entity scheduled and device saved: %s (%s)", device_name, device_type)

    config_entry.async_on_unload(
        async_dispatcher_connect(hass, SIGNAL_DEVICE_PAIRED, paired_callback)
    )
    config_entry.async_on_unload(
        async_dispatcher_connect(hass, SIGNAL_DEVICE_REPAIRED, paired_callback)
    )
