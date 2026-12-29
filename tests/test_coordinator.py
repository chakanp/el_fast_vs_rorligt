from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.el_fast_vs_rorligt.const import (
    CONF_CONSUMPTION_ENTITY,
    CONF_FIXED_PRICE,
    CONF_NORDPOOL_ENTITY,
    DOMAIN,
    PERIODS,
)
from custom_components.el_fast_vs_rorligt.coordinator import ElDiffCoordinator


@dataclass
class FakeState:
    state: str
    attributes: dict = field(default_factory=dict)


class FakeStateMachine:
    def __init__(self) -> None:
        self._states: dict[str, FakeState] = {}

    def set(self, entity_id: str, state: str, attributes: dict | None = None) -> None:
        self._states[entity_id] = FakeState(state=state, attributes=attributes or {})

    def get(self, entity_id: str) -> FakeState | None:
        return self._states.get(entity_id)


def make_coordinator(fixed_price: float = 0.85) -> tuple[ElDiffCoordinator, FakeStateMachine]:
    states = FakeStateMachine()
    hass = SimpleNamespace(
        states=states,
        config=SimpleNamespace(config_dir="/tmp/ha_test"),
        loop=MagicMock(),
    )
    entry = SimpleNamespace(
        entry_id="test_entry_1",
        data={
            CONF_CONSUMPTION_ENTITY: "sensor.accumulated_consumption_byleslingan_40",
            CONF_NORDPOOL_ENTITY: "sensor.nordpool_kwh_se3_sek_3_10_025",
            CONF_FIXED_PRICE: fixed_price,
        },
        options={},
    )

    with patch(
        "custom_components.el_fast_vs_rorligt.coordinator.Store"
    ) as store_cls:
        store_instance = MagicMock()
        store_instance.async_load = AsyncMock(return_value=None)
        store_instance.async_save = AsyncMock()
        store_cls.return_value = store_instance

        coordinator = ElDiffCoordinator(hass, entry)
        coordinator.async_set_updated_data = MagicMock()

    return coordinator, states


def build_today_prices(default_price: float = 1.0) -> list[float]:
    return [default_price for _ in range(96)]


@pytest.mark.asyncio
async def test_quarter_hour_delta_and_cost_calculation() -> None:
    """Testar 15-minuters delta med olika kvartspriser i Nordpools today-lista."""
    coordinator, states = make_coordinator(fixed_price=0.80)
    prices = build_today_prices(1.00)
    prices[40] = 1.20  # 10:00-10:14
    prices[41] = 0.50  # 10:15-10:29

    states.set(
        "sensor.nordpool_kwh_se3_sek_3_10_025",
        "1.20",
        {"today": prices, "unit": "kWh"},
    )
    states.set(
        "sensor.accumulated_consumption_byleslingan_40",
        "10.0",
        {"unit_of_measurement": "kWh"},
    )

    with patch(
        "custom_components.el_fast_vs_rorligt.coordinator.dt_util.now",
        return_value=datetime(2026, 12, 29, 10, 0, 0),
    ):
        data = await coordinator._async_update_data()

    assert data["last_kwh"] == 10.0
    assert data["diff"]["day"] == 0.0
    assert data["spot_cost_day"] == 0.0
    assert data["fixed_cost_day"] == 0.0

    states.set(
        "sensor.accumulated_consumption_byleslingan_40",
        "12.0",
        {"unit_of_measurement": "kWh"},
    )
    with patch(
        "custom_components.el_fast_vs_rorligt.coordinator.dt_util.now",
        return_value=datetime(2026, 12, 29, 10, 15, 0),
    ):
        data = await coordinator._async_update_data()

    assert data["last_kwh"] == 12.0
    assert data["current_quarter_price"] == 1.20
    assert data["spot_cost_day"] == pytest.approx(2.40)
    assert data["fixed_cost_day"] == pytest.approx(1.60)
    assert data["diff"]["day"] == pytest.approx(0.80)
    assert data["diff"]["hour"] == pytest.approx(0.80)

    states.set(
        "sensor.accumulated_consumption_byleslingan_40",
        "13.0",
        {"unit_of_measurement": "kWh"},
    )
    with patch(
        "custom_components.el_fast_vs_rorligt.coordinator.dt_util.now",
        return_value=datetime(2026, 12, 29, 10, 30, 0),
    ):
        data = await coordinator._async_update_data()

    assert data["spot_cost_day"] == pytest.approx(2.90)
    assert data["fixed_cost_day"] == pytest.approx(2.40)
    assert data["diff"]["day"] == pytest.approx(0.50)
    assert data["diff"]["month"] == pytest.approx(0.50)
    assert data["diff"]["year"] == pytest.approx(0.50)
    coordinator._store.async_save.assert_awaited()


@pytest.mark.asyncio
async def test_midnight_reset_and_meter_rollover() -> None:
    """Testar att dag/timme nollställs vid midnatt men vecka/månad/år ackumuleras vidare."""
    coordinator, states = make_coordinator(fixed_price=1.00)
    prices = build_today_prices(1.50)
    prices[0] = 0.70  # 00:00-00:14

    states.set(
        "sensor.nordpool_kwh_se3_sek_3_10_025",
        "1.50",
        {"today": prices},
    )

    states.set("sensor.accumulated_consumption_byleslingan_40", "20.0")
    with patch(
        "custom_components.el_fast_vs_rorligt.coordinator.dt_util.now",
        return_value=datetime(2026, 12, 29, 23, 45, 0),
    ):
        await coordinator._async_update_data()

    states.set("sensor.accumulated_consumption_byleslingan_40", "24.0")
    with patch(
        "custom_components.el_fast_vs_rorligt.coordinator.dt_util.now",
        return_value=datetime(2026, 12, 29, 23, 45, 0),
    ):
        data_before = await coordinator._async_update_data()

    assert data_before["diff"]["day"] == pytest.approx(2.00)
    assert data_before["diff"]["week"] == pytest.approx(2.00)

    states.set("sensor.accumulated_consumption_byleslingan_40", "0.5")
    with patch(
        "custom_components.el_fast_vs_rorligt.coordinator.dt_util.now",
        return_value=datetime(2026, 12, 30, 0, 0, 0),
    ):
        data_after = await coordinator._async_update_data()

    assert data_after["spot_cost_day"] == pytest.approx(0.35)
    assert data_after["fixed_cost_day"] == pytest.approx(0.50)
    assert data_after["diff"]["hour"] == pytest.approx(-0.15)
    assert data_after["diff"]["day"] == pytest.approx(-0.15)
    assert data_after["diff"]["week"] == pytest.approx(1.85)
    assert data_after["diff"]["month"] == pytest.approx(1.85)
    assert data_after["diff"]["year"] == pytest.approx(1.85)


@pytest.mark.asyncio
async def test_reset_periods_selective_and_with_last_kwh() -> None:
    """Testar selektiv nollställning och reset_last_kwh i async_reset_periods."""
    coordinator, states = make_coordinator(fixed_price=0.90)
    states.set("sensor.accumulated_consumption_byleslingan_40", "42.5")

    coordinator.state_data["last_kwh"] = 10.0
    coordinator.state_data["spot_cost_day"] = 12.0
    coordinator.state_data["fixed_cost_day"] = 9.0
    coordinator.state_data["diff"] = {
        "hour": 1.0,
        "day": 3.0,
        "week": 8.0,
        "month": 25.0,
        "year": 120.0,
    }

    with patch(
        "custom_components.el_fast_vs_rorligt.coordinator.dt_util.now",
        return_value=datetime(2026, 12, 29, 15, 0, 0),
    ):
        await coordinator.async_reset_periods(periods=["day", "week"], reset_last_kwh=False)

    assert coordinator.state_data["diff"]["day"] == 0.0
    assert coordinator.state_data["diff"]["week"] == 0.0
    assert coordinator.state_data["spot_cost_day"] == 0.0
    assert coordinator.state_data["fixed_cost_day"] == 0.0
    assert coordinator.state_data["diff"]["hour"] == 1.0
    assert coordinator.state_data["diff"]["month"] == 25.0
    assert coordinator.state_data["diff"]["year"] == 120.0
    assert coordinator.state_data["last_kwh"] == 10.0

    with patch(
        "custom_components.el_fast_vs_rorligt.coordinator.dt_util.now",
        return_value=datetime(2026, 12, 29, 15, 0, 0),
    ):
        await coordinator.async_reset_periods(periods=["all"], reset_last_kwh=True)

    for period in PERIODS:
        assert coordinator.state_data["diff"][period] == 0.0
    assert coordinator.state_data["last_kwh"] == 42.5
    assert coordinator._store.async_save.await_count == 2
    assert coordinator.async_set_updated_data.call_count == 2


@pytest.mark.asyncio
async def test_wh_to_kwh_conversion_in_delta_and_reset() -> None:
    """Testar att Wh konverteras till kWh vid delta och vid reset_last_kwh."""
    coordinator, states = make_coordinator(fixed_price=0.80)
    prices = build_today_prices(1.20)

    states.set(
        "sensor.nordpool_kwh_se3_sek_3_10_025",
        "1.20",
        {"today": prices},
    )
    states.set(
        "sensor.accumulated_consumption_byleslingan_40",
        "5000",
        {"unit_of_measurement": "Wh"},
    )

    with patch(
        "custom_components.el_fast_vs_rorligt.coordinator.dt_util.now",
        return_value=datetime(2026, 12, 29, 14, 0, 0),
    ):
        data = await coordinator._async_update_data()

    assert data["last_kwh"] == pytest.approx(5.0)
    assert data["diff"]["day"] == 0.0

    states.set(
        "sensor.accumulated_consumption_byleslingan_40",
        "7500",
        {"unit_of_measurement": "Wh"},
    )
    with patch(
        "custom_components.el_fast_vs_rorligt.coordinator.dt_util.now",
        return_value=datetime(2026, 12, 29, 14, 15, 0),
    ):
        data = await coordinator._async_update_data()

    assert data["last_kwh"] == pytest.approx(7.5)
    assert data["spot_cost_day"] == pytest.approx(3.0)
    assert data["fixed_cost_day"] == pytest.approx(2.0)
    assert data["diff"]["day"] == pytest.approx(1.0)

    states.set(
        "sensor.accumulated_consumption_byleslingan_40",
        "12500",
        {"unit_of_measurement": "Wh"},
    )
    with patch(
        "custom_components.el_fast_vs_rorligt.coordinator.dt_util.now",
        return_value=datetime(2026, 12, 29, 14, 30, 0),
    ):
        await coordinator.async_reset_periods(periods=["all"], reset_last_kwh=True)

    assert coordinator.state_data["last_kwh"] == pytest.approx(12.5)


@pytest.mark.asyncio
async def test_fallback_to_main_state_when_today_list_missing() -> None:
    """Testar fallback till huvudvärdet när today-listan saknas eller är för kort."""
    coordinator, states = make_coordinator(fixed_price=1.00)

    states.set("sensor.nordpool_kwh_se3_sek_3_10_025", "1.60", {})
    states.set(
        "sensor.accumulated_consumption_byleslingan_40",
        "10.0",
        {"unit_of_measurement": "kWh"},
    )
    with patch(
        "custom_components.el_fast_vs_rorligt.coordinator.dt_util.now",
        return_value=datetime(2026, 12, 29, 10, 0, 0),
    ):
        await coordinator._async_update_data()

    states.set(
        "sensor.accumulated_consumption_byleslingan_40",
        "12.0",
        {"unit_of_measurement": "kWh"},
    )
    with patch(
        "custom_components.el_fast_vs_rorligt.coordinator.dt_util.now",
        return_value=datetime(2026, 12, 29, 10, 15, 0),
    ):
        data = await coordinator._async_update_data()

    assert data["current_quarter_price"] == pytest.approx(1.60)
    assert data["diff"]["day"] == pytest.approx(1.20)

    states.set(
        "sensor.nordpool_kwh_se3_sek_3_10_025",
        "0.75",
        {"today": [1.0, 1.1]},
    )
    states.set(
        "sensor.accumulated_consumption_byleslingan_40",
        "14.0",
        {"unit_of_measurement": "kWh"},
    )
    with patch(
        "custom_components.el_fast_vs_rorligt.coordinator.dt_util.now",
        return_value=datetime(2026, 12, 29, 10, 30, 0),
    ):
        data = await coordinator._async_update_data()

    assert data["current_quarter_price"] == pytest.approx(0.75)
    assert data["diff"]["day"] == pytest.approx(0.70)


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_state", ["unavailable", "unknown", "not_a_number"])
async def test_invalid_or_unavailable_consumption_preserves_state(bad_state: str) -> None:
    """Testar att unavailable eller icke-numeriskt mätarvärde bevarar state_data."""
    coordinator, states = make_coordinator(fixed_price=0.80)
    prices = build_today_prices(1.20)

    states.set(
        "sensor.nordpool_kwh_se3_sek_3_10_025",
        "1.20",
        {"today": prices},
    )

    states.set(
        "sensor.accumulated_consumption_byleslingan_40",
        "10.0",
        {"unit_of_measurement": "kWh"},
    )
    with patch(
        "custom_components.el_fast_vs_rorligt.coordinator.dt_util.now",
        return_value=datetime(2026, 12, 29, 10, 0, 0),
    ):
        await coordinator._async_update_data()

    states.set(
        "sensor.accumulated_consumption_byleslingan_40",
        "12.0",
        {"unit_of_measurement": "kWh"},
    )
    with patch(
        "custom_components.el_fast_vs_rorligt.coordinator.dt_util.now",
        return_value=datetime(2026, 12, 29, 10, 15, 0),
    ):
        before = await coordinator._async_update_data()

    assert before["last_kwh"] == pytest.approx(12.0)
    assert before["spot_cost_day"] == pytest.approx(2.40)
    assert before["fixed_cost_day"] == pytest.approx(1.60)
    assert before["diff"]["day"] == pytest.approx(0.80)

    states.set(
        "sensor.accumulated_consumption_byleslingan_40",
        bad_state,
        {"unit_of_measurement": "kWh"},
    )
    with patch(
        "custom_components.el_fast_vs_rorligt.coordinator.dt_util.now",
        return_value=datetime(2026, 12, 29, 10, 30, 0),
    ):
        during_error = await coordinator._async_update_data()

    assert during_error["last_kwh"] == pytest.approx(12.0)
    assert during_error["spot_cost_day"] == pytest.approx(2.40)
    assert during_error["fixed_cost_day"] == pytest.approx(1.60)
    assert during_error["diff"]["day"] == pytest.approx(0.80)
    assert during_error["diff"]["hour"] == pytest.approx(0.80)

    states.set(
        "sensor.accumulated_consumption_byleslingan_40",
        "13.0",
        {"unit_of_measurement": "kWh"},
    )
    with patch(
        "custom_components.el_fast_vs_rorligt.coordinator.dt_util.now",
        return_value=datetime(2026, 12, 29, 10, 45, 0),
    ):
        after = await coordinator._async_update_data()

    assert after["last_kwh"] == pytest.approx(13.0)
    assert after["spot_cost_day"] == pytest.approx(3.60)
    assert after["fixed_cost_day"] == pytest.approx(2.40)
    assert after["diff"]["day"] == pytest.approx(1.20)
