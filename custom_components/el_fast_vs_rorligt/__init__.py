from __future__ import annotations

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN, PERIODS
from .coordinator import ElDiffCoordinator

PLATFORMS: list[Platform] = [Platform.SENSOR]
SERVICE_RESET_PERIODS = "reset_periods"

RESET_SCHEMA = vol.Schema(
    {
        vol.Optional("periods", default=["all"]): vol.All(
            cv.ensure_list,
            [vol.In([*PERIODS, "all"])],
        ),
        vol.Optional("reset_last_kwh", default=False): cv.boolean,
    }
)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    coordinator = ElDiffCoordinator(hass, entry)
    await coordinator.async_load_storage()
    await coordinator.async_request_refresh()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    coordinator.start_quarter_schedule()
    entry.async_on_unload(coordinator.stop_quarter_schedule)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    if not hass.services.has_service(DOMAIN, SERVICE_RESET_PERIODS):

        async def _handle_reset_periods(call: ServiceCall) -> None:
            periods = call.data.get("periods", ["all"])
            reset_last_kwh = call.data.get("reset_last_kwh", False)
            for coord in hass.data.get(DOMAIN, {}).values():
                if isinstance(coord, ElDiffCoordinator):
                    await coord.async_reset_periods(periods, reset_last_kwh)

        hass.services.async_register(
            DOMAIN,
            SERVICE_RESET_PERIODS,
            _handle_reset_periods,
            schema=RESET_SCHEMA,
        )

    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    coordinator: ElDiffCoordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.async_set_updated_data(coordinator.state_data)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
        if not hass.data[DOMAIN] and hass.services.has_service(
            DOMAIN, SERVICE_RESET_PERIODS
        ):
            hass.services.async_remove(DOMAIN, SERVICE_RESET_PERIODS)
    return unload_ok
