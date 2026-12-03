#!/usr/bin/env bash
set -euo pipefail
SRC=Industrial-DataSheets
DST=data/datasheets
mkdir -p "$DST/sensors" "$DST/instruments"

cp "$SRC/1893_datasheet.pdf"                                   "$DST/sensors/NXP_MPL3115A2_altimeter_datasheet.pdf"
cp "$SRC/1899_HTU21D.pdf"                                      "$DST/sensors/TE_HTU21D_humidity_temperature_datasheet.pdf"
cp "$SRC/BST-BMP180-DS000-09.pdf"                              "$DST/sensors/Bosch_BMP180_pressure_datasheet.pdf"
cp "$SRC/BST-BMP280-DS001-11.pdf"                              "$DST/sensors/Bosch_BMP280_pressure_datasheet.pdf"
cp "$SRC/Digital+humidity+and+temperature+sensor+AM2302.pdf"   "$DST/sensors/Aosong_AM2302_DHT22_humidity_temperature_datasheet.pdf"
cp "$SRC/Digital+humidity+and+temperature+sensor+AM2303.pdf"   "$DST/sensors/Aosong_AM2303_humidity_temperature_datasheet.pdf"
cp "$SRC/DHT22.pdf"                                            "$DST/sensors/Aosong_AM2303_module_datasheet.pdf"
cp "$SRC/DS18B20.pdf"                                          "$DST/sensors/Maxim_DS18B20_temperature_datasheet.pdf"
cp "$SRC/hdc1008.pdf"                                          "$DST/sensors/TI_HDC1008_humidity_temperature_datasheet.pdf"
cp "$SRC/MAX31855.pdf"                                         "$DST/sensors/Maxim_MAX31855_thermocouple_datasheet.pdf"
cp "$SRC/SLHT5.pdf"                                            "$DST/sensors/Sonbest_SLHT5_humidity_temperature_datasheet.pdf"
cp "$SRC/tmp006ug.pdf"                                         "$DST/sensors/TI_TMP006_IR_temperature_user_guide.pdf"
cp "$SRC/Data+Sheet+DS1000E.pdf"                               "$DST/instruments/Rigol_DS1000E_oscilloscope_datasheet.pdf"
cp "$SRC/Users Guide DS1000E.pdf"                              "$DST/instruments/Rigol_DS1000E_oscilloscope_user_guide.pdf"
cp "$SRC/Sources.txt"                                          data/SOURCES.md

# sanity check: every PDF must extract text
for f in "$DST"/*/*.pdf; do
  n=$(pdftotext "$f" - | wc -w); printf '%6d words  %s\n' "$n" "$f"
done
