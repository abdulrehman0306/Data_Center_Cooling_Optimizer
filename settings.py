"""Settings and assumptions of the project. Temperatures in C, power in kW."""

WEATHER_YEAR = 2025
WEATHER_FILE = "data/weather_frankfurt_2025.csv"

# ASSUMPTION: there is no public measured load of a whole data center hall.
IT_LOAD_NOMINAL_KW = 1000.0
IT_LOAD_DAILY_SWING = 0.05      # +5 % in the afternoon, -5 % at night
IT_LOAD_PEAK_HOUR = 15          # local time
IT_LOAD_WEEKEND_FACTOR = 0.95   # 5 % less on Saturday and Sunday

# ASSUMPTION: temperature steps of the free cooling path, typical design values.
# The cooling tower cannot cool its water down to the wet-bulb temperature.
TOWER_APPROACH_K = 4.0
# The heat exchanger between tower water and chilled water needs a difference too.
HEAT_EXCHANGER_APPROACH_K = 2.0
# Chilled water comes back this much warmer than it was supplied.
CHW_DELTA_T_K = 6.0
