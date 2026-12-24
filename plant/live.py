"""The plant as it changes from second to second, driven by the PLC commands.

plant.py finds the steady state for the year runs. Here the water loops, the
hall air and the equipment need time, so start sequences and faults can be seen.
The equipment models are the same.
"""

import settings
from plant.chiller import chiller_capacity_kw, chiller_power_kw
from plant.hall import coil_cooling_kw, hall_heat_kw, hall_step, server_inlet_c
from plant.plant import hx_heat_per_degree
from plant.pumps import heat_flow_kw_per_k, pump_power_kw
from plant.servers import server_fan_extra_kw
from plant.tank import Tank, possible_flow_m3_per_h, tank_step
from plant.tower import TOWER_UA_KW_PER_K, fan_power_kw, tower_heat_kw
from plc_link.plant_types import PlantInputs

KJ_PER_M3_K = settings.WATER_DENSITY_KG_PER_M3 * settings.WATER_HEAT_CAPACITY_KJ_PER_KG_K
UNITS = range(3)


class LivePlant:
    """State of the plant. Temperatures in C, powers in kW, flows in m3/h."""

    def __init__(self, it_load_kw=1000.0, wet_bulb_c=10.0):
        self.it_load_kw = it_load_kw
        self.fan_sensitivity = 0.0      # extra server power in warm air, see servers.py
        self.server_fan_extra_kw = 0.0
        self.wet_bulb_c = wet_bulb_c

        self.return_air_c = 33.0
        self.chw_supply_c = 12.0
        self.chw_return_c = 20.0
        self.tower_water_c = 20.0
        self.condenser_out_c = 20.0     # water in the condensers and the mixing pipe
        self.mixing_share = 0.0         # real position of the mixing valve, 0 to 1
        self.server_inlet_c = 25.0
        self.tank = Tank(cold_m3=settings.TANK_VOLUME_M3 / 2, cold_c=10.0, warm_c=20.0)

        # Seconds since each command was given, 0 = off.
        self.chiller_on_s = [0.0] * 3
        self.valve_on_s = [0.0] * 3
        self.chw_pump_on_s = [0.0] * 3
        self.cw_pump_on_s = [0.0] * 3
        self.fan_on_s = 0.0
        self.chiller_load_kw = [0.0] * 3

        # Faults that a test or an operator can switch on.
        self.chiller_fault = [False] * 3
        self.chw_pump_fault = [False] * 3
        self.cw_pump_fault = [False] * 3
        self.fan_fault = False
        self.mixing_valve_stuck = False
        self.condenser_sensor_error_k = 0.0
        self.chiller_no_feedback = [False] * 3
        self.chw_pump_no_feedback = [False] * 3
        self.cw_pump_no_feedback = [False] * 3

        self.cooling_load_kw = 0.0      # heat that the water takes from the coils
        # Heat that the coils take from the air. At the start they are still cold.
        self.air_cooling_kw = hall_heat_kw(it_load_kw)
        self.chiller_power_kw = 0.0
        self.chiller_cooling_kw = 0.0
        self.free_cooling_kw = 0.0
        self.tower_heat_kw = 0.0
        self.tank_flow = 0.0
        self.tank_gain_kwh = 0.0
        self.chw_flow = 0.0
        self.cw_flow = 0.0

        # Water temperatures between the units.
        self.chiller_unit_power_kw = [0.0] * 3
        self.chiller_inlet_c = self.chw_return_c
        self.condenser_in_c = self.tower_water_c    # behind the mixing valve
        self.tower_side_c = self.tower_water_c      # before it

    # --- Which equipment really runs -------------------------------------------

    def _running(self, on_s, start_s, fault, no_feedback):
        """A unit runs some time after its command, but not with a fault."""
        return [on_s[i] >= start_s and not fault[i] and not no_feedback[i] for i in UNITS]

    def chillers_running(self):
        return self._running(self.chiller_on_s, settings.CHILLER_START_S,
                             self.chiller_fault, self.chiller_no_feedback)

    def chw_pumps_running(self):
        return self._running(self.chw_pump_on_s, settings.PUMP_START_S,
                             self.chw_pump_fault, self.chw_pump_no_feedback)

    def cw_pumps_running(self):
        return self._running(self.cw_pump_on_s, settings.PUMP_START_S,
                             self.cw_pump_fault, self.cw_pump_no_feedback)

    def fan_running(self):
        return self.fan_on_s >= settings.PUMP_START_S and not self.fan_fault

    # --- One time step ---------------------------------------------------------

    def step(self, commands, step_s):
        """Move the plant forward by step_s seconds with the PLC commands."""
        def count(on_s, command):
            return on_s + step_s if command else 0.0

        for i in UNITS:
            self.chiller_on_s[i] = count(self.chiller_on_s[i], commands.bChillerRun[i])
            self.valve_on_s[i] = count(self.valve_on_s[i], commands.bChillerValve[i])
            self.chw_pump_on_s[i] = count(self.chw_pump_on_s[i], commands.bChwPumpRun[i])
            self.cw_pump_on_s[i] = count(self.cw_pump_on_s[i], commands.bCwPumpRun[i])
        self.fan_on_s = count(self.fan_on_s, commands.bFanRun)

        self.chw_flow = sum(self.chw_pumps_running()) * settings.CHW_PUMP_FLOW_M3_PER_H * commands.fChwPumpSpeed / 100
        self.cw_flow = sum(self.cw_pumps_running()) * settings.CW_PUMP_FLOW_M3_PER_H

        self._move_mixing_valve(commands.fMixingValve / 100, step_s)

        if self.chw_flow > 0:
            self._cool_water(commands, step_s)
        else:
            # Without flow nothing is cooled and the hall heats up.
            self.cooling_load_kw = self.chiller_cooling_kw = 0.0
            self.chiller_load_kw = [0.0] * 3
            self.chiller_unit_power_kw = [0.0] * 3
            self.free_cooling_kw = self.chiller_power_kw = 0.0
            self.tank_flow = self.tank_gain_kwh = 0.0
            self.tower_side_c = self.condenser_in_c = self.tower_water_c
        self._warm_hall(step_s)
        self._cool_tower_water(commands.fFanSpeed / 100, step_s)

    def _move_mixing_valve(self, wanted_share, step_s):
        """The valve needs some time. A stuck valve stays where it is."""
        if self.mixing_valve_stuck:
            return
        way = step_s / settings.MIXING_VALVE_TRAVEL_S
        self.mixing_share += min(max(wanted_share - self.mixing_share, -way), way)

    def _cool_water(self, commands, step_s):
        """Hall, tank, free cooling and chillers."""
        step_h = step_s / 3600
        # The tank flow can only be a part of the pumped flow.
        most = self.chw_flow / 2
        wanted = min(max(commands.fTankFlowM3h, -most), most)
        self.tank_flow = possible_flow_m3_per_h(self.tank, wanted, step_h)
        charge = max(self.tank_flow, 0.0)
        discharge = max(-self.tank_flow, 0.0)
        hall_flow = self.chw_flow - charge
        plant_flow = self.chw_flow - discharge

        # Hall
        hall_supply_c = (discharge * self.tank.cold_c + (hall_flow - discharge) * self.chw_supply_c) / hall_flow
        cooling_kw = coil_cooling_kw(self.return_air_c, hall_supply_c, hall_flow)
        self.chw_return_c = hall_supply_c + cooling_kw / heat_flow_kw_per_k(hall_flow)
        self.cooling_load_kw = cooling_kw

        # Water that goes back to the plant
        water_c = ((hall_flow - discharge) * self.chw_return_c + charge * self.tank.warm_c) / plant_flow
        chw = heat_flow_kw_per_k(plant_flow)
        # Only the water that the mixing valve does not send back comes from the tower.
        tower_side = heat_flow_kw_per_k(self.cw_flow) * (1 - self.mixing_share)

        # Free cooling heat exchanger, then the chillers
        self.free_cooling_kw = 0.0
        self.tower_side_c = self.tower_water_c
        if commands.bFreeCoolingValve and tower_side > 0:
            self.free_cooling_kw = hx_heat_per_degree(chw, tower_side) * (water_c - self.tower_water_c)
            water_c -= self.free_cooling_kw / chw
            self.tower_side_c += self.free_cooling_kw / tower_side

        self.chiller_inlet_c = water_c
        self.condenser_in_c = (self.mixing_share * self.condenser_out_c
                               + (1 - self.mixing_share) * self.tower_side_c)
        wanted_kw = max(chw * (water_c - commands.fChwSetpointC), 0.0)
        self._load_chillers(wanted_kw, commands.fChwSetpointC, self.condenser_in_c, step_s)
        water_c -= self.chiller_cooling_kw / chw

        self.tank, self.tank_gain_kwh = tank_step(self.tank, self.tank_flow, self.chw_supply_c, self.chw_return_c, step_h)

        # The water in the pipes slows the change of the supply temperature.
        self.chw_supply_c += chw * (water_c - self.chw_supply_c) * step_s / (settings.CHW_LOOP_VOLUME_M3 * KJ_PER_M3_K)

    def _warm_hall(self, step_s):
        """The air follows the water with a delay, because the coils store heat."""
        self.server_fan_extra_kw = server_fan_extra_kw(self.it_load_kw, self.server_inlet_c, self.fan_sensitivity)
        # The hall uses the old value here, so that no heat gets lost in a step.
        self.return_air_c = hall_step(self.return_air_c, self.it_power_kw(), self.air_cooling_kw, step_s)
        share = step_s / settings.HALL_COIL_DELAY_S
        self.air_cooling_kw += share * (self.cooling_load_kw - self.air_cooling_kw)
        self.server_inlet_c = server_inlet_c(self.return_air_c, self.air_cooling_kw)

    def _load_chillers(self, wanted_kw, chw_temp_c, condenser_in_c, step_s):
        """Share the load between the running chillers.

        A chiller cannot jump to a new load, neither up nor down. So after a trip
        the other chiller needs time to take over, and cooling is missing.
        """
        running = self.chillers_running()
        capacity_kw = chiller_capacity_kw(chw_temp_c, condenser_in_c)
        change_kw = capacity_kw * step_s / settings.CHILLER_RAMP_S
        share_kw = min(wanted_kw / max(sum(running), 1), capacity_kw)
        self.chiller_cooling_kw = self.chiller_power_kw = 0.0
        for i in UNITS:
            if not running[i]:
                self.chiller_load_kw[i] = self.chiller_unit_power_kw[i] = 0.0
                continue
            old_kw = self.chiller_load_kw[i]
            self.chiller_load_kw[i] = min(max(share_kw, old_kw - change_kw), old_kw + change_kw)
            self.chiller_cooling_kw += self.chiller_load_kw[i]
            self.chiller_unit_power_kw[i] = chiller_power_kw(self.chiller_load_kw[i], chw_temp_c, condenser_in_c)
            self.chiller_power_kw += self.chiller_unit_power_kw[i]

    def _cool_tower_water(self, fan_speed, step_s):
        """Condenser water loop, tower and tower basin."""
        # The water in the condensers takes the heat, also when it does not flow.
        self.tower_heat_kw = 0.0
        to_tower_kw = leaving_kw = 0.0
        if self.cw_flow > 0:
            # Water that leaves to the tower is replaced by water from the tower side.
            tower_side = heat_flow_kw_per_k(self.cw_flow) * (1 - self.mixing_share)
            leaving_kw = tower_side * (self.condenser_out_c - self.tower_side_c)
            to_tower_kw = tower_side * (self.condenser_out_c - self.tower_water_c)
            if self.fan_running():
                self.tower_heat_kw = tower_heat_kw(
                    self.condenser_out_c, self.wet_bulb_c, tower_side, fan_speed, TOWER_UA_KW_PER_K)
        surplus_kw = self.chiller_cooling_kw + self.chiller_power_kw - leaving_kw
        self.condenser_out_c += surplus_kw * step_s / (settings.CONDENSER_LOOP_VOLUME_M3 * KJ_PER_M3_K)
        surplus_kw = to_tower_kw - self.tower_heat_kw
        self.tower_water_c += surplus_kw * step_s / (settings.TOWER_BASIN_VOLUME_M3 * KJ_PER_M3_K)

    def stored_heat_kwh(self):
        """Heat in the hall and in all water, counted from 0 C."""
        return (
            settings.HALL_HEAT_STORAGE_KJ_PER_K * self.return_air_c / 3600
            # Coils: the more they cool the air, the colder they are.
            - settings.HALL_COIL_DELAY_S * self.air_cooling_kw / 3600
            + settings.CHW_LOOP_VOLUME_M3 * KJ_PER_M3_K * self.chw_supply_c / 3600
            + settings.CONDENSER_LOOP_VOLUME_M3 * KJ_PER_M3_K * self.condenser_out_c / 3600
            + settings.TOWER_BASIN_VOLUME_M3 * KJ_PER_M3_K * self.tower_water_c / 3600
            + self.tank.heat_content_kwh()
        )

    def it_power_kw(self):
        """Power of the servers, with the extra power of their fans."""
        return self.it_load_kw + self.server_fan_extra_kw

    def heat_in_kw(self):
        """Heat that enters: servers, hall fans and chiller motors."""
        return hall_heat_kw(self.it_power_kw()) + self.chiller_power_kw

    def cooling_power_kw(self, commands):
        """Electric power of the cooling at this moment, same parts as in plant.py."""
        chw_pumps = sum(self.chw_pumps_running())
        chw_flow_each = self.chw_flow / chw_pumps if chw_pumps else 0.0
        return (
            self.chiller_power_kw
            + chw_pumps * pump_power_kw(chw_flow_each, settings.CHW_PUMP_FLOW_M3_PER_H, settings.CHW_PUMP_HEAD_M)
            + sum(self.cw_pumps_running()) * pump_power_kw(
                settings.CW_PUMP_FLOW_M3_PER_H, settings.CW_PUMP_FLOW_M3_PER_H, settings.CW_PUMP_HEAD_M)
            + (fan_power_kw(commands.fFanSpeed / 100) if self.fan_running() else 0.0)
            + settings.HALL_FAN_POWER_KW
        )

    # --- What the PLC sees -----------------------------------------------------

    def sensors(self):
        """All sensor values and feedbacks as PlantInputs."""
        s = PlantInputs()
        s.fChwSupplyC = self.chw_supply_c
        s.fChwReturnC = self.chw_return_c
        s.fTowerWaterC = self.tower_water_c
        s.fServerInletC = self.server_inlet_c
        s.fCoolingLoadKw = self.cooling_load_kw
        s.fCondenserInC = self.condenser_in_c + self.condenser_sensor_error_k
        s.fTankColdPercent = 100 * self.tank.cold_m3 / settings.TANK_VOLUME_M3
        s.bChillerHealthy[:] = [not fault for fault in self.chiller_fault]
        s.bChwPumpHealthy[:] = [not fault for fault in self.chw_pump_fault]
        s.bCwPumpHealthy[:] = [not fault for fault in self.cw_pump_fault]
        s.bChillerFeedback[:] = self.chillers_running()
        s.bChwPumpFeedback[:] = self.chw_pumps_running()
        s.bCwPumpFeedback[:] = self.cw_pumps_running()
        s.bFanHealthy = not self.fan_fault
        s.bFanFeedback = self.fan_running()

        # All open chillers share the water equally.
        is_open = [on_s >= settings.VALVE_OPEN_S for on_s in self.valve_on_s]
        chillers_open = max(sum(is_open), 1)
        chw_ok = self.chw_flow / chillers_open >= settings.FLOW_SWITCH_CHW_M3_PER_H
        cw_ok = self.cw_flow / chillers_open >= settings.FLOW_SWITCH_CW_M3_PER_H
        s.bChwFlow[:] = [valve and chw_ok for valve in is_open]
        s.bCwFlow[:] = [valve and cw_ok for valve in is_open]
        s.bOnline = True
        return s
