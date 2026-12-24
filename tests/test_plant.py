"""Tests of the plant model against hand calculations and energy balances."""

import pytest

import settings
from inputs.wet_bulb import saturation_pressure_hpa
from plant import chiller, hall, tank, tower
from plant.heat_exchange import effectiveness
from plant.plant import plant_step, pue
from plant.pumps import heat_flow_kw_per_k, pump_power_kw

OPERATING_POINTS = [
    # wet-bulb, supply water, chillers, free cooling
    (-5.0, 8.0, 0, True),
    (2.0, 8.0, 1, True),
    (8.0, 12.0, 2, True),
    (14.0, 16.0, 2, False),
    (23.0, 10.0, 2, False),
]


# --- Single parts, compared with hand calculations -------------------------


def test_chiller_power_matches_hand_calculation():
    # 500 kW of cooling, 10 C chilled water, 20 C condenser water.
    # Capacity curve 1.29132 -> 815.8 x 1.29132 = 1053.5 kW, part load 0.4746
    # Efficiency curve 0.86102, part load curve 0.48509
    # Power = 1053.5 / 6.74 x 0.86102 x 0.48509 = 65.3 kW
    assert chiller.chiller_capacity_kw(10, 20) == pytest.approx(1053.5, abs=0.2)
    assert chiller.chiller_power_kw(500, 10, 20) == pytest.approx(65.3, abs=0.1)


def test_chiller_reaches_reference_cop_at_reference_point():
    # The data set gives 815.8 kW and COP 6.74 at 8.89 / 26.67 C.
    capacity = chiller.chiller_capacity_kw(8.89, 26.67)
    power = chiller.chiller_power_kw(capacity, 8.89, 26.67)
    assert capacity == pytest.approx(815.8, rel=0.02)
    assert capacity / power == pytest.approx(6.74, rel=0.04)


def test_mixing_valve_by_hand():
    # What enters the condensers is a mix of warm outlet water and tower side water.
    r = plant_step(1000, 8.0, 13.0, 1, True)
    flow = heat_flow_kw_per_k(300)
    tower_side_c = r["tower_water_c"] + r["free_cooling_kw"] / (flow * (1 - r["mixing_share"]))
    outlet_c = r["condenser_in_c"] + (r["chiller_cooling_kw"] + r["chiller_power_kw"]) / flow
    mixed_c = r["mixing_share"] * outlet_c + (1 - r["mixing_share"]) * tower_side_c
    assert tower_side_c < settings.CONDENSER_MIN_C
    assert 0 < r["mixing_share"] < settings.MIXING_VALVE_MAX_SHARE
    assert mixed_c == pytest.approx(settings.CONDENSER_SETPOINT_C, abs=0.01)
    assert r["condenser_in_c"] == settings.CONDENSER_SETPOINT_C


def test_mixing_valve_costs_free_cooling_and_only_acts_when_needed(monkeypatch):
    cold, warm = (1000, 8.0, 13.0, 1, True), (1000, 18.0, 10.0, 2, False)
    with_valve, warm_with_valve = plant_step(*cold), plant_step(*warm)
    monkeypatch.setattr(settings, "CONDENSER_SETPOINT_C", None)
    without, warm_without = plant_step(*cold), plant_step(*warm)
    assert without["condenser_in_c"] < settings.CONDENSER_MIN_C
    assert with_valve["free_cooling_kw"] < without["free_cooling_kw"]
    assert with_valve["cooling_power_kw"] > without["cooling_power_kw"]
    assert warm_with_valve == warm_without


def test_chiller_efficiency_stays_constant_above_the_published_range():
    assert chiller.chiller_power_kw(500, 18, 20) == chiller.chiller_power_kw(500, 12.78, 20)


def test_half_flow_needs_one_eighth_of_the_pump_power():
    # 100 m3/h and 25 m: 0.02778 m3/s x 245.25 kPa / 0.65 = 10.48 kW
    full = pump_power_kw(100, 100, 25)
    assert full == pytest.approx(10.48, abs=0.01)
    assert pump_power_kw(50, 100, 25) == pytest.approx(full / 8)


def test_heat_exchanger_effectiveness_by_hand():
    # NTU 1, flow ratio 0.5: (1 - e^-0.5) / (1 - 0.5 e^-0.5) = 0.5647
    assert effectiveness(10, 10, 20) == pytest.approx(0.5647, abs=0.0001)
    assert effectiveness(10, 10, 10) == pytest.approx(0.5)


def test_tower_reaches_its_design_point():
    water_flow = heat_flow_kw_per_k(300)
    water_in = 25.0 + settings.TOWER_DESIGN_HEAT_KW / water_flow
    heat = tower.tower_heat_kw(water_in, 21.0, water_flow, 1.0, tower.TOWER_UA_KW_PER_K)
    assert heat == pytest.approx(settings.TOWER_DESIGN_HEAT_KW, rel=0.001)


def test_tower_uses_the_same_vapour_pressure_as_the_weather_module():
    temp_c = 18.0
    vapour = float(saturation_pressure_hpa(temp_c))
    water_share = 0.622 * vapour / (tower.AIR_PRESSURE_HPA - vapour)
    expected = 1.006 * temp_c + water_share * (2501 + 1.86 * temp_c)
    assert tower.saturated_air_enthalpy_kj_per_kg(temp_c) == pytest.approx(expected)


def test_pue_by_hand():
    # 1000 kW IT + 200 kW cooling + 80 kW other loads (8 %) = 1280 kW
    assert pue(1000, 200) == pytest.approx(1.28)


# --- The hall ---------------------------------------------------------------


def test_coils_remove_exactly_the_heat_in_steady_state():
    heat = hall.hall_heat_kw(1000)
    flow = hall.needed_flow_m3_per_h(heat, 12.0)
    result = plant_step(1000, 14.0, 12.0, 2, False)
    air_flow = settings.HALL_AIR_KW_PER_K
    # Go back from the inlet temperature to the return air temperature.
    return_air = result["server_inlet_c"] + heat / air_flow * (1 - settings.HALL_RECIRCULATION)
    assert hall.coil_cooling_kw(return_air, 12.0, flow) == pytest.approx(heat, rel=0.001)


def test_hall_heats_up_without_cooling():
    # 1050 kW on 10000 kJ/K for 60 s: 1050 x 60 / 10000 = 6.3 K
    warmer = hall.hall_step(35.0, 1000, 0.0, 60.0)
    assert warmer - 35.0 == pytest.approx(6.3)


# --- Energy balances ----------------------------------------------------------


@pytest.mark.parametrize("wet_bulb, supply, chillers, free_cooling", OPERATING_POINTS)
def test_all_heat_ends_up_in_the_tower(wet_bulb, supply, chillers, free_cooling):
    r = plant_step(1000, wet_bulb, supply, chillers, free_cooling)
    heat_in = 1000 + settings.HALL_FAN_POWER_KW + r["chiller_power_kw"]
    assert r["missing_cooling_kw"] == pytest.approx(0, abs=0.01)
    assert r["rejected_kw"] == pytest.approx(heat_in, rel=0.0001)

    # The tower model alone must reject the same heat at these temperatures.
    pumps = 2 if free_cooling else chillers
    # The mixing valve keeps a part of the water away from the tower.
    flow = heat_flow_kw_per_k(pumps * settings.CW_PUMP_FLOW_M3_PER_H) * (1 - r["mixing_share"])
    water_in = r["tower_water_c"] + r["rejected_kw"] / flow
    tower_heat = tower.tower_heat_kw(water_in, wet_bulb, flow, r["fan_speed"], tower.TOWER_UA_KW_PER_K)
    assert tower_heat == pytest.approx(heat_in, rel=0.001)


def test_tank_keeps_the_energy_balance_over_a_day():
    store = tank.Tank(cold_m3=50.0, cold_c=10.0, warm_c=18.0)
    start_kwh = store.heat_content_kwh()
    put_in_kwh = 0.0
    step_h = 0.25
    for step in range(96):
        wanted = 60.0 if step < 48 else -60.0
        flow = tank.possible_flow_m3_per_h(store, wanted, step_h)
        # Water that enters brings its heat, the same volume leaves with its own.
        if flow > 0:
            put_in_kwh += flow * step_h * tank.KWH_PER_M3_K * (9.0 - store.warm_c)
        else:
            put_in_kwh += -flow * step_h * tank.KWH_PER_M3_K * (17.0 - store.cold_c)
        store, gain_kwh = tank.tank_step(store, flow, 9.0, 17.0, step_h)
        put_in_kwh += gain_kwh
        assert -1e-9 <= store.cold_m3 <= settings.TANK_VOLUME_M3 + 1e-9
    assert store.heat_content_kwh() - start_kwh == pytest.approx(put_in_kwh, abs=0.01)


def test_discharging_the_tank_saves_chiller_work_and_charging_costs_it():
    store = tank.Tank(cold_m3=100.0, cold_c=12.0, warm_c=20.0)
    normal = plant_step(1000, 14.0, 12.0, 2, False)
    discharge = plant_step(1000, 14.0, 12.0, 2, False, tank_flow_m3_per_h=-30.0, tank=store)
    charge = plant_step(1000, 14.0, 12.0, 2, False, tank_flow_m3_per_h=30.0, tank=store)
    assert discharge["chiller_cooling_kw"] < normal["chiller_cooling_kw"] < charge["chiller_cooling_kw"]

    # Heat that the plant did not cool went into the tank water.
    tank_kw = 30.0 * tank.KWH_PER_M3_K * (discharge["hall_return_c"] - store.cold_c)
    total = discharge["chiller_cooling_kw"] + tank_kw
    assert total == pytest.approx(discharge["heat_kw"], rel=0.001)


# --- Behaviour ------------------------------------------------------------------


def test_warmer_water_needs_more_flow_and_then_warms_the_servers():
    cold = plant_step(1000, 5.0, 10.0, 0, True)
    warm = plant_step(1000, 5.0, 14.0, 0, True)
    too_warm = plant_step(1000, 5.0, 18.0, 0, True)
    assert cold["hall_flow_m3_per_h"] < warm["hall_flow_m3_per_h"]
    assert cold["server_inlet_c"] <= settings.SERVER_INLET_SETPOINT_C + 0.01
    assert too_warm["server_inlet_c"] > settings.SERVER_INLET_LIMIT_C


def test_one_chiller_too_few_shows_missing_cooling():
    r = plant_step(1050, 23.0, 8.0, 1, False)
    assert r["missing_cooling_kw"] > 100


def test_bypass_keeps_the_smallest_flow_through_the_chillers():
    # At 8 C the hall takes only 60 m3/h, two chillers need 2 x 31.5 = 63 m3/h.
    r = plant_step(1000, 14.0, 8.0, 2, False)
    assert r["hall_flow_m3_per_h"] == pytest.approx(60, abs=0.01)
    assert r["plant_flow_m3_per_h"] == pytest.approx(63)
    # The bypass moves water but no heat, so the chillers cool the same heat.
    assert r["cooling_needed_kw"] == pytest.approx(r["heat_kw"], rel=0.0001)
