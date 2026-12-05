"""
title: Datasheet Engineering Calculator
author: datasheet-assistant project (EPF)
version: 0.1.0
description: Deterministic calculations from the datasheet formulas (units, BMP180/BMP280 altitude, HTU21D dew point, MAX31855 frame decoding). Let code calculate, let the LLM explain.
"""

import math

from pydantic import BaseModel, Field


# Pressure in Pa, voltage in V, current in A per unit. Temperature is handled separately (offsets).
_PRESSURE = {"pa": 1.0, "hpa": 100.0, "mbar": 100.0, "kpa": 1000.0, "bar": 1e5,
             "atm": 101325.0, "mmhg": 133.322387415, "torr": 101325.0 / 760, "psi": 6894.757293168,
             "inhg": 3386.389}
_VOLTAGE = {"v": 1.0, "mv": 1e-3, "uv": 1e-6, "µv": 1e-6}
_CURRENT = {"a": 1.0, "ma": 1e-3, "ua": 1e-6, "µa": 1e-6, "na": 1e-9}
_TEMPERATURE = {"c", "f", "k"}


def _unit(u: str) -> str:
    u = u.strip().lower().replace("°", "").replace(" ", "")
    return {"celsius": "c", "degc": "c", "fahrenheit": "f", "degf": "f", "kelvin": "k",
            "millibar": "mbar", "μv": "µv", "μa": "µa"}.get(u, u)


def _to_celsius(v: float, u: str) -> float:
    return {"c": v, "f": (v - 32) * 5 / 9, "k": v - 273.15}[u]


def _from_celsius(v: float, u: str) -> float:
    return {"c": v, "f": v * 9 / 5 + 32, "k": v + 273.15}[u]


def _signed(value: int, bits: int) -> int:
    return value - (1 << bits) if value & (1 << (bits - 1)) else value


class Tools:
    class Valves(BaseModel):
        SEA_LEVEL_HPA: float = Field(
            default=1013.25, description="Default sea-level pressure p0 in hPa (BMP180 datasheet §3.6)")
        DECIMALS: int = Field(default=2, description="Decimals in the results")

    def __init__(self):
        self.valves = self.Valves()

    def _r(self, x: float) -> float:
        return round(x, self.valves.DECIMALS)

    def convert_units(self, value: float, from_unit: str, to_unit: str) -> str:
        """
        Convert a value between units of the same quantity. Use it for every unit conversion
        instead of computing it yourself.
        Temperature: C, F, K. Pressure: Pa, hPa, mbar, kPa, bar, atm, mmHg, torr, psi, inHg.
        Voltage: V, mV, uV. Current: A, mA, uA, nA.
        :param value: The number to convert.
        :param from_unit: Unit of the value, e.g. "C", "hPa", "mV".
        :param to_unit: Unit wanted, e.g. "F", "kPa", "V".
        :return: The converted value with its unit.
        """
        f, t = _unit(from_unit), _unit(to_unit)
        if f in _TEMPERATURE and t in _TEMPERATURE:
            result = _from_celsius(_to_celsius(value, f), t)
            return f"{value} {from_unit} = {self._r(result)} {to_unit}"
        for table in (_PRESSURE, _VOLTAGE, _CURRENT):
            if f in table and t in table:
                result = value * table[f] / table[t]
                return f"{value} {from_unit} = {result:.6g} {to_unit}"   # 6 significant digits
        return (f"Error: cannot convert '{from_unit}' to '{to_unit}'. Both units must be the same "
                "quantity (temperature, pressure, voltage or current).")

    def pressure_to_altitude(self, pressure_hpa: float, sea_level_hpa: float = 0.0) -> str:
        """
        Altitude in metres from a measured pressure, with the international barometric formula
        of the BMP180 datasheet §3.6: altitude = 44330 * (1 - (p / p0) ** (1 / 5.255)).
        Valid for BMP180, BMP280 and MPL3115A2 readings (convert kPa to hPa first).
        :param pressure_hpa: Measured pressure in hPa.
        :param sea_level_hpa: Sea-level pressure p0 in hPa. 0 means the default (1013.25 hPa).
        :return: The altitude in metres and the p0 used.
        """
        p0 = sea_level_hpa or self.valves.SEA_LEVEL_HPA
        if pressure_hpa <= 0 or p0 <= 0:
            return "Error: pressures must be positive (in hPa)."
        altitude = 44330 * (1 - (pressure_hpa / p0) ** (1 / 5.255))
        return (f"Altitude = {self._r(altitude)} m for p = {pressure_hpa} hPa and p0 = {p0} hPa "
                "(BMP180 datasheet §3.6, international barometric formula).")

    def sea_level_pressure(self, pressure_hpa: float, altitude_m: float) -> str:
        """
        Sea-level pressure p0 from a measured pressure and a known altitude, with the BMP180
        datasheet §3.7 formula: p0 = p / (1 - altitude / 44330) ** 5.255.
        :param pressure_hpa: Measured pressure in hPa.
        :param altitude_m: Known altitude of the sensor in metres.
        :return: The sea-level pressure in hPa.
        """
        if pressure_hpa <= 0 or altitude_m >= 44330:
            return "Error: pressure must be positive and altitude below 44330 m."
        p0 = pressure_hpa / (1 - altitude_m / 44330) ** 5.255
        return (f"Sea-level pressure p0 = {self._r(p0)} hPa for p = {pressure_hpa} hPa at "
                f"{altitude_m} m (BMP180 datasheet §3.7).")

    def dew_point(self, temp_c: float, rh_percent: float) -> str:
        """
        Dew point temperature from air temperature and relative humidity, with the HTU21D(F)
        datasheet formula (p. 16, constants A = 8.1332, B = 1762.39, C = 235.66).
        Also usable with HDC1008, AM2302/DHT22, AM2303 and SLHT5 readings.
        :param temp_c: Air temperature in °C.
        :param rh_percent: Relative humidity in %RH (0-100).
        :return: The dew point in °C.
        """
        if not 0 < rh_percent <= 100:
            return "Error: relative humidity must be between 0 and 100 %RH."
        a, b, c = 8.1332, 1762.39, 235.66
        pp = 10 ** (a - b / (temp_c + c))                      # partial pressure in mmHg
        td = -(b / (math.log10(rh_percent * pp / 100) - a) + c)
        return (f"Dew point = {self._r(td)} °C at {temp_c} °C and {rh_percent} %RH "
                "(HTU21D(F) datasheet p. 16).")

    def decode_max31855(self, raw_frame: str) -> str:
        """
        Decode a 32-bit MAX31855 SPI frame (datasheet p. 10, Tables 2-5): thermocouple
        temperature D[31:18] (signed 14-bit, 0.25 °C), fault bit D16, internal (cold-junction)
        temperature D[15:4] (signed 12-bit, 0.0625 °C), and fault bits SCV (D2), SCG (D1), OC (D0).
        :param raw_frame: The 32-bit frame as hex ("0x01901900") or binary ("0b0000...") or decimal.
        :return: Both temperatures and the fault flags.
        """
        try:
            frame = int(raw_frame.strip().replace("_", "").replace(" ", ""), 0)
        except ValueError:
            return "Error: give the frame as hex (0x...), binary (0b...) or decimal."
        if not 0 <= frame < 1 << 32:
            return "Error: the frame must fit in 32 bits."
        tc = _signed(frame >> 18, 14) * 0.25
        internal = _signed((frame >> 4) & 0xFFF, 12) * 0.0625
        faults = [name for bit, name in ((2, "SCV: short to VCC"), (1, "SCG: short to GND"),
                                         (0, "OC: open thermocouple")) if frame >> bit & 1]
        fault = frame >> 16 & 1
        text = (f"Frame 0x{frame:08X}: thermocouple = {tc} °C, internal (cold junction) = "
                f"{internal} °C, fault bit D16 = {fault}")
        text += f", faults: {', '.join(faults)}" if faults else ", no fault bits set"
        if fault:
            text += ". With a fault, the thermocouple value is not valid"
        return text + " (MAX31855 datasheet p. 10)."
