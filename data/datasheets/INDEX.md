# Datasheet corpus index

Overview of the 14 documents available to the assistant: which part each file covers, aliases,
and headline specifications. Use it to find the right document and to answer comparison
questions ("which sensors measure humidity?"). Exact values with all their conditions are in
each datasheet. When this index and a datasheet disagree, the datasheet is authoritative.

Abbreviations: T = temperature, RH = relative humidity, P = pressure, typ = typical.

## 1. Parts overview

| Part | Aliases | Manufacturer | Device type | Measures | Interface | File(s) |
|---|---|---|---|---|---|---|
| AM2302 | **DHT22** | Aosong (Guangzhou) | Humidity + temperature sensor | RH, T | Aosong single-wire bus (not Dallas 1-Wire) | `sensors/Aosong_AM2302_DHT22_humidity_temperature_datasheet.pdf` |
| AM2303 | – | Aosong (Guangzhou) | Humidity + temperature sensor (T via an internal DS18B20) | RH, T | Aosong single-wire bus | `sensors/Aosong_AM2303_humidity_temperature_datasheet.pdf`, `sensors/Aosong_AM2303_module_datasheet.pdf` |
| BMP180 | successor of BMP085 | Bosch Sensortec | Digital barometric pressure sensor | P, T | I²C | `sensors/Bosch_BMP180_pressure_datasheet.pdf` |
| BMP280 | successor of BMP180 | Bosch Sensortec | Digital barometric pressure sensor | P, T | I²C, SPI (3/4-wire) | `sensors/Bosch_BMP280_pressure_datasheet.pdf` |
| MPL3115A2 | Xtrinsic MPL3115A2 | Freescale (now NXP) | Precision altimeter / barometer | P, altitude, T | I²C | `sensors/NXP_MPL3115A2_altimeter_datasheet.pdf` |
| DS18B20 | – | Maxim Integrated (Dallas) | Digital thermometer | T | Dallas 1-Wire (parasite power possible) | `sensors/Maxim_DS18B20_temperature_datasheet.pdf` |
| MAX31855 | – | Maxim Integrated | Cold-junction-compensated thermocouple-to-digital converter | T (thermocouple + cold junction) | SPI (read-only) | `sensors/Maxim_MAX31855_thermocouple_datasheet.pdf` |
| HTU21D(F) | HTU21D, HTU21DF (F = PTFE filter) | MEAS (Measurement Specialties, now TE Connectivity) | Humidity + temperature sensor | RH, T | I²C | `sensors/TE_HTU21D_humidity_temperature_datasheet.pdf` |
| HDC1008 | – | Texas Instruments | Humidity + temperature sensor | RH, T | I²C | `sensors/TI_HDC1008_humidity_temperature_datasheet.pdf` |
| TMP006 | – | Texas Instruments | Non-contact infrared (thermopile) temperature sensor | Object T (contactless), die T | Digital interface (details are in the TMP006 datasheet, not in this corpus) | `sensors/TI_TMP006_IR_temperature_user_guide.pdf` (**user guide**, not the datasheet) |
| SLHT5 (-1 to -5) | based on Sensirion SHT10/11/15/71/75 | Sonbest (Shanghai) | Soil temperature + humidity probe | RH, T, dew point | 2-wire serial (DATA + SCK) | `sensors/Sonbest_SLHT5_humidity_temperature_datasheet.pdf` |
| DS1102E, DS1052E, DS1102D, DS1052D | Rigol DS1000E / DS1000D series | RIGOL Technologies | Digital storage oscilloscope (D = + 16-ch logic analyzer) | Voltage waveforms | USB device/host, RS-232 | `instruments/Rigol_DS1000E_oscilloscope_datasheet.pdf`, `instruments/Rigol_DS1000E_oscilloscope_user_guide.pdf` |

## 2. Sensors by quantity measured

- **Temperature only:** DS18B20, MAX31855 (thermocouple), TMP006 (contactless IR)
- **Humidity + temperature:** AM2302/DHT22, AM2303, HTU21D(F), HDC1008, SLHT5
- **Pressure (+ temperature):** BMP180, BMP280
- **Pressure / altitude (+ temperature):** MPL3115A2 (computes altitude directly); BMP180/BMP280
  can give altitude through the barometric formula in their datasheets

## 3. Key specifications (summary)

Values were taken from the datasheet text and checked against it on 2026-12-03 (corrections from the page-level check behind `mcp/specs.json` added the same day). The BMP180 (p. 6), BMP280 (p. 8) and MPL3115A2 (p. 5) table values were also checked on the rendered PDF pages. Conditions in parentheses.

### Humidity + temperature sensors

| Part | Supply voltage | RH range / accuracy | T range | T accuracy | Notes |
|---|---|---|---|---|---|
| AM2302 / DHT22 | 3.3–5.5 V DC (p. 1); electrical table p. 5: 3.3 / typ 5 / max 6 V | 0–100 %RH; ±2 %RH (max ±5 %RH) | −40 to 80 °C | ±0.5 °C | Resolution 0.1 %RH / 0.1 °C. 40-bit frame (16-bit RH + 16-bit T + 8-bit checksum). Interval between reads > 2 s. Wait 1 s after power-up. 100 nF decoupling cap recommended. Cable up to 100 m |
| AM2303 (sensor doc) | 3.3–5.5 V DC | 0–100 %RH; ±2 %RH (max ±5 %RH) | −40 to 100 °C | ±0.3 °C | T measured by an internal DS18B20. Cable up to 100 m |
| AM2303 (module doc) | 3.3–6 V DC | 0–100 %RH; ±2 %RH (max ±5 %RH) | −40 to 125 °C | ±0.2 °C | Average sensing period 2 s. Pins: 1 VDD, 2 DATA, 3 NULL, 4 GND. Cable up to 20 m. Different data format (8-bit integer + 8-bit decimal parts) |
| HTU21D(F) | 1.5–3.6 V (typ 3.0 V); peak 3.8 V | 0–100 %RH; typ ±2 %RH (optimal 5–95 %RH) | −40 to +125 °C | typ ±0.3 °C @ 25 °C | I²C address **0x40**. Resolution selectable (RH/T 8/12 to 12/14 bit). 14-bit T measuring time typ 44 ms / max 50 ms |
| HDC1008 | 2.7 / typ 3 / 5.5 V (recommended, p. 4); front page says 3–5 V | 0–100 %RH; ±4 %RH | operating −20 to 85 °C (functional −40 to 125 °C) | typ ±0.2 °C, max ±0.4 °C (5 °C < TA < 60 °C) | 14-bit resolution. I²C address **0x40–0x43** (pins ADR0/ADR1). Sleep 200 nA. Ready ≤ 15 ms after power-up |
| SLHT5 | 3–5.5 V | 0–100 %RH; ±1.8 to ±4.5 %RH depending on variant | −40 to +123.8 °C | ±0.3 to ±0.5 °C @ 25 °C | Variants: -1 (SHT10, ±4.5 %RH), -2 (SHT11, ±3.0), -3 (SHT15, ±2.0), -4 (SHT71, ±3.0), -5 (SHT75, ±1.8). Wires: red VDD, black/green GND, blue DATA, yellow SCK. Short 2-page document |

### Pressure / altitude sensors

| Part | Supply voltage | Pressure range | Pressure accuracy | T accuracy | Notes |
|---|---|---|---|---|---|
| BMP180 | VDD 1.8–3.6 V (typ 2.5 V); VDDIO 1.62–3.6 V | 300–1100 hPa (+9000 to −500 m) | Absolute (VDD = 3.3 V, 300…1100 hPa): −4.0 / typ −1.0 / +2.0 hPa at 0…+65 °C, −6.0 / typ −1.0 / +4.5 hPa at −20…0 °C; relative ±0.12 hPa (≈ ±1 m) | ±0.5 °C typ @ 25 °C (−1.5…+1.5); ±1.0 °C typ over 0…65 °C | I²C write 0xEE / read 0xEF (7-bit **0x77**). 5 µA at 1 sample/s (standard mode). Datasheet gives altitude and sea-level pressure formulas (§3.6, §3.7) |
| BMP280 | VDD 1.71–3.6 V (typ 1.8 V); VDDIO 1.2–3.6 V | 300–1100 hPa (+9000 to −500 m) | Absolute typ ±1.0 hPa (300…1100 hPa, 0…65 °C; summary page: 950…1050 hPa, 0…40 °C), typ ±1.7 hPa (−20…0 °C); relative ±0.12 hPa (≈ ±1 m) | ±0.5 °C @ 25 °C; ±1.0 °C over 0…65 °C | I²C up to 3.4 MHz, address **0x76** (SDO→GND) or **0x77** (SDO→VDDIO). SPI up to 10 MHz. 2.7 µA @ 1 Hz. T range −40…+85 °C. PDF metadata title wrongly says "BMA150" |
| MPL3115A2 | 1.95 / typ 2.5 / 3.6 V (VDDIO 1.62 / 1.8 / 3.6 V in the p. 6 table; front page says 1.6 V) | 50–110 kPa | Absolute ±0.4 kPa (50–110 kPa; min/max over 0…50 °C, typ over −10…70 °C); relative typ ±0.05 kPa (pressure change 70–110 kPa, constant T in −10…50 °C), ±0.1 kPa (T change −10…50 °C, constant P). Table conditions: VDD = 2.5 V, 25 °C | ±1 °C @ 25 °C; ±3 °C over range | I²C up to 400 kHz, 7-bit address **0x60** (write 0xC0 / read 0xC1). Altitude resolution down to 0.1 m. 32-sample FIFO. Operating −40 to 85 °C |

### Temperature sensors

| Part | Supply voltage | T range | Accuracy | Resolution / timing | Notes |
|---|---|---|---|---|---|
| DS18B20 | 3.0–5.5 V (or parasite power from data line) | −55 to +125 °C | ±0.5 °C from −10 to +85 °C | 9–12 bit selectable; 12-bit conversion 750 ms max | Unique 64-bit serial code, so many sensors can share one 1-Wire bus. Packages TO-92, SO-8, µSOP |
| MAX31855 | 3.0–3.6 V (typ 3.3 V); abs. max 4.0 V | Thermocouple reading −270 to +1800 °C; IC operating −40 to +125 °C | K-type (TA −20…+85 °C): ±2 °C for thermocouple −200…+700 °C, ±4 °C for +700…+1350 °C; ±6 °C for −270…+1372 °C at TA −40…+125 °C | 14-bit, 0.25 °C (thermocouple); 0.0625 °C (cold junction); conversion typ 70 / max 100 ms | Versions for K, J, N, T, S, R, E thermocouples. Detects open thermocouple and shorts to GND/VCC. **PDF text extraction shows "°C" as "NC", "µ" as "F"** (fixed in `rag_text/`) |
| TMP006 | not in the user guide | – | – | – | User guide covers measurement setup, field of view (≈180°), PCB layout and calibration (S0 coefficient). It does **not** contain the electrical datasheet specs |

### Instrument

| Model | Bandwidth | Sample rate | Record length | Input | Notes |
|---|---|---|---|---|---|
| DS1102E / DS1102D | 100 MHz | 1 GSa/s real-time; 25 GSa/s equivalent | 16 kpts normal, up to 1 Mpts long memory | 1 MΩ ±2 % ∥ 18 pF ±3 pF; 2 mV/div–10 V/div; 8-bit ADC | 2 analog channels + external trigger. D models add a 16-channel logic analyzer. 20 automatic measurements, FFT, pass/fail |
| DS1052E / DS1052D | 50 MHz | 1 GSa/s real-time; 10 GSa/s equivalent | same | same | Maximum input voltage: see the datasheet (CAT I/II ratings and probe-dependent) |

## 4. Known pitfalls

- **DHT22 = AM2302.** The original file named `DHT22.pdf` is actually an **AM2303** module
  datasheet. It is now `Aosong_AM2303_module_datasheet.pdf`.
- **The two AM2303 documents disagree** on supply voltage (3.3–5.5 V vs 3.3–6 V), T range
  (−40…100 °C vs −40…125 °C), T accuracy (±0.3 vs ±0.2 °C), cable length (100 m vs 20 m) and data
  format. Answers should cite which document they use.
- **Aosong "1-wire" is not Dallas 1-Wire.** AM2302/AM2303 cannot share a DS18B20 1-Wire bus or
  use a Dallas 1-Wire library.
- **I²C address conflicts:** HTU21D (0x40) and HDC1008 (0x40 when ADR0 = ADR1 = GND) clash on the same bus
  unless the HDC1008 ADR pins are changed. BMP180 (0x77) clashes with BMP280 when the BMP280
  SDO is tied to VDDIO (0x77); tie SDO to GND to get 0x76.
- **Voltage levels:** BMP180, BMP280, MPL3115A2 and HTU21D are 3.3 V-max parts, and the MAX31855
  must stay at 3.0–3.6 V. Do not power them from 5 V directly. AM2302, DS18B20 and HDC1008
  accept 5 V.
- **Datasheets that contradict themselves:** AM2302 supply (3.3–5.5 V on p. 1 vs max 6 V on
  p. 5), HDC1008 supply (3–5 V on the front page vs 2.7–5.5 V recommended on p. 4) and MPL3115A2
  VDDIO (1.6 V vs 1.62 V). Answers should give the conservative range and cite the page.
- **Units:** BMP180/BMP280 use hPa and MPL3115A2 uses kPa (1 kPa = 10 hPa).
- **TMP006:** only the user guide is available, so electrical specs are not in the corpus.
- **SLHT5:** a short machine-translated document. Many details point to Sensirion datasheets
  that are not in the corpus.

## 5. Buses and I²C addresses (which sensors can share a bus)

Which sensors can be used on the same I²C bus? Two devices can share an I²C bus only if their
7-bit addresses differ. Addresses are from the datasheets (see section 3).

| Sensor | I²C address (7-bit) | Set by | Can share an I²C bus with |
|---|---|---|---|
| HTU21D(F) | 0x40 | fixed | BMP180, BMP280, MPL3115A2; HDC1008 only if its ADR0/ADR1 pins select 0x41–0x43 |
| HDC1008 | 0x40–0x43 | ADR0/ADR1 pins (0x40 when both are GND) | BMP180, BMP280, MPL3115A2; HTU21D only at 0x41–0x43 |
| BMP180 | 0x77 | fixed | HTU21D, HDC1008, MPL3115A2; BMP280 only with BMP280 SDO to GND (0x76) |
| BMP280 | 0x76 (SDO to GND) or 0x77 (SDO to VDDIO) | SDO pin | HTU21D, HDC1008, MPL3115A2; BMP180 only at 0x76 |
| MPL3115A2 | 0x60 | fixed | HTU21D, HDC1008, BMP180, BMP280 |

Parts that are **not** on I²C: DS18B20 (Dallas 1-Wire), AM2302/DHT22 and AM2303 (Aosong
single-wire bus), MAX31855 (SPI, read-only), SLHT5 (2-wire serial DATA + SCK). The TMP006
address is not in the corpus (only its user guide is available).
