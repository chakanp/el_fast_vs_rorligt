from __future__ import annotations

from datetime import datetime
import logging
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CONSUMPTION_ENTITY,
    CONF_FIXED_PRICE,
    CONF_NORDPOOL_ENTITY,
    DEFAULT_FIXED_PRICE,
    DOMAIN,
    PERIODS,
    STORAGE_VERSION,
)

_LOGGER = logging.getLogger(__name__)


class ElDiffCoordinator(DataUpdateCoordinator[dict]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=None,
        )
        self.entry = entry
        self._unsub_timer: CALLBACK_TYPE | None = None
        self._store = Store(hass, STORAGE_VERSION, f"{DOMAIN}_{entry.entry_id}.json")
        self.state_data = {
            "last_kwh": None,
            "last_period_keys": {p: None for p in PERIODS},
            "diff": {p: 0.0 for p in PERIODS},
            "spot_cost_day": 0.0,
            "fixed_cost_day": 0.0,
            "current_quarter_price": None,
        }

    @property
    def fixed_price(self) -> float:
        return float(
            self.entry.options.get(
                CONF_FIXED_PRICE,
                self.entry.data.get(CONF_FIXED_PRICE, DEFAULT_FIXED_PRICE),
            )
        )

    async def async_load_storage(self) -> None:
        saved = await self._store.async_load()
        if isinstance(saved, dict):
            self.state_data["last_kwh"] = saved.get("last_kwh")
            self.state_data["spot_cost_day"] = float(saved.get("spot_cost_day", 0.0))
            self.state_data["fixed_cost_day"] = float(saved.get("fixed_cost_day", 0.0))
            self.state_data["current_quarter_price"] = saved.get("current_quarter_price")
            for p in PERIODS:
                self.state_data["last_period_keys"][p] = saved.get("last_period_keys", {}).get(p)
                self.state_data["diff"][p] = float(saved.get("diff", {}).get(p, 0.0))
        self.async_set_updated_data(self.state_data)

    def start_quarter_schedule(self) -> None:
        self.stop_quarter_schedule()

        @callback
        def _handle_quarter(_now: datetime) -> None:
            self.hass.async_create_task(self.async_request_refresh())

        self._unsub_timer = async_track_time_change(
            self.hass,
            _handle_quarter,
            minute=[0, 15, 30, 45],
            second=0,
        )

    def stop_quarter_schedule(self) -> None:
        if self._unsub_timer is not None:
            self._unsub_timer()
            self._unsub_timer = None

    def _period_keys(self, now: datetime) -> dict[str, str]:
        iso_year, iso_week, _ = now.isocalendar()
        return {
            "hour": now.strftime("%Y-%m-%dT%H"),
            "day": now.strftime("%Y-%m-%d"),
            "week": f"{iso_year}-W{iso_week:02d}",
            "month": now.strftime("%Y-%m"),
            "year": now.strftime("%Y"),
        }

    @staticmethod
    def _normalize_price_to_sek(price: float, attrs: dict) -> float:
        """Konvertera Nordpool-pris till SEK/kWh om det rapporteras i öre."""
        unit = str(attrs.get("unit") or attrs.get("unit_of_measurement") or "").lower()
        if "öre" in unit or "ore" in unit:
            return price / 100.0
        if "sek" in unit or "kr" in unit:
            return price
        # Fallback om enhet saknas i attributen
        if price > 20.0:
            return price / 100.0
        return price

    def _get_quarter_price(self, now: datetime) -> float | None:
        entity_id = self.entry.data[CONF_NORDPOOL_ENTITY]
        state = self.hass.states.get(entity_id)
        if state is None:
            return None

        attrs = state.attributes or {}
        today_list = attrs.get("today")
        idx = (now.hour * 4) + (now.minute // 15)
        if isinstance(today_list, list) and len(today_list) > idx and today_list[idx] is not None:
            try:
                raw_price = float(today_list[idx])
                return self._normalize_price_to_sek(raw_price, attrs)
            except (ValueError, TypeError):
                pass

        try:
            raw_price = float(state.state)
            return self._normalize_price_to_sek(raw_price, attrs)
        except (ValueError, TypeError):
            return None

    async def _async_update_data(self) -> dict:
        now = dt_util.now()
        keys = self._period_keys(now)
        last_keys = self.state_data["last_period_keys"]

        for period in PERIODS:
            if last_keys.get(period) != keys[period]:
                self.state_data["diff"][period] = 0.0
                last_keys[period] = keys[period]
                if period == "day":
                    self.state_data["spot_cost_day"] = 0.0
                    self.state_data["fixed_cost_day"] = 0.0

        cons_entity = self.entry.data[CONF_CONSUMPTION_ENTITY]
        cons_state = self.hass.states.get(cons_entity)
        spot_price = self._get_quarter_price(now)
        fixed_price = self.fixed_price

        if cons_state is not None and spot_price is not None:
            try:
                total_kwh = float(cons_state.state)
                if cons_state.attributes.get("unit_of_measurement") == "Wh":
                    total_kwh /= 1000.0

                prev_kwh = self.state_data["last_kwh"]
                if prev_kwh is None:
                    delta_kwh = 0.0
                elif total_kwh < prev_kwh:
                    delta_kwh = total_kwh
                else:
                    delta_kwh = total_kwh - prev_kwh

                diff_delta = delta_kwh * (spot_price - fixed_price)
                for period in PERIODS:
                    self.state_data["diff"][period] = round(
                        self.state_data["diff"][period] + diff_delta, 4
                    )

                self.state_data["spot_cost_day"] = round(
                    self.state_data["spot_cost_day"] + (delta_kwh * spot_price), 4
                )
                self.state_data["fixed_cost_day"] = round(
                    self.state_data["fixed_cost_day"] + (delta_kwh * fixed_price), 4
                )
                self.state_data["last_kwh"] = total_kwh
                self.state_data["current_quarter_price"] = spot_price
            except (ValueError, TypeError):
                _LOGGER.warning("Ogiltigt värde från %s", cons_entity)

        await self._store.async_save(self.state_data)
        return self.state_data

    async def async_reset_periods(
        self,
        periods: list[str] | None = None,
        reset_last_kwh: bool = False,
    ) -> None:
        """Nollställ valda perioder och spara direkt."""
        if not periods or "all" in periods:
            targets = list(PERIODS)
        else:
            targets = [p for p in periods if p in PERIODS]

        now = dt_util.now()
        current_keys = self._period_keys(now)

        for period in targets:
            self.state_data["diff"][period] = 0.0
            self.state_data["last_period_keys"][period] = current_keys[period]
            if period == "day":
                self.state_data["spot_cost_day"] = 0.0
                self.state_data["fixed_cost_day"] = 0.0

        if reset_last_kwh:
            cons_entity = self.entry.data[CONF_CONSUMPTION_ENTITY]
            cons_state = self.hass.states.get(cons_entity)
            if cons_state is not None:
                try:
                    total_kwh = float(cons_state.state)
                    if cons_state.attributes.get("unit_of_measurement") == "Wh":
                        total_kwh /= 1000.0
                    self.state_data["last_kwh"] = total_kwh
                except (ValueError, TypeError):
                    self.state_data["last_kwh"] = None
            else:
                self.state_data["last_kwh"] = None

        await self._store.async_save(self.state_data)
        self.async_set_updated_data(self.state_data)