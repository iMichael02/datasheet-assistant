#!/usr/bin/env python3
"""Step 4.5: build clean text versions of PDFs whose default (pypdf) extraction is broken.

- Aosong AM2302/AM2303: pypdf splits the text into one character per line -> use `pdftotext -layout`.
- Maxim MAX31855: symbol font maps '°' to 'N' and 'µ' to 'F' (e.g. '+125NC', '900 1500 FA') -> repair.
Output: data/datasheets/rag_text/<name>.md. Upload these to Open WebUI INSTEAD of the matching PDFs.
"""
import re, subprocess, pathlib

SRC = pathlib.Path("data/datasheets/sensors")
OUT = pathlib.Path("data/datasheets/rag_text"); OUT.mkdir(exist_ok=True)

def pdftotext(pdf):
    return subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True, check=True).stdout

def tidy(t):
    t = t.replace("\f", "\n\n---\n\n")                       # page breaks
    t = re.sub(r"[ \t]{3,}", "  ", t)                          # collapse layout padding
    t = re.sub(r"�+", "", t)                              # decorative footer glyphs
    t = re.sub(r"(?m)^.*Thomas Liu \(Sales Manager\).*$\n?", "", t)  # repeated Aosong footer
    t = re.sub(r"(?m)^.*Email: thomasliu\S*\s*$\n?", "", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip() + "\n"

def fix_maxim_symbols(t):
    t = re.sub(r"(?<=[\d+])\s?NC\b", "°C", t)                 # +125NC -> +125°C
    t = t.replace("/NC", "/°C")                                # mW/NC, FV/NC -> /°C
    t = re.sub(r"(?<![A-Za-z])NC(?=\b|/)", "°C", t)          # unit columns, (NC), NC/V; keeps DNC pin
    t = re.sub(r"(?<=\d)FV\b", "µV", t)                        # 41.276FV -> 41.276µV
    t = re.sub(r"(?<=\d)\s?FA\b", " µA", t)                    # 900 1500 FA -> µA
    t = re.sub(r"(?<=\d)\s?Fs\b", " µs", t)                    # timing in µs
    t = re.sub(r"\bFV\b", "µV", t); t = re.sub(r"\bFA\b", "µA", t)
    return t

jobs = {
    "Aosong_AM2302_DHT22_humidity_temperature_datasheet.pdf": None,
    "Aosong_AM2303_humidity_temperature_datasheet.pdf": None,
    "Aosong_AM2303_module_datasheet.pdf": None,
    "Maxim_MAX31855_thermocouple_datasheet.pdf": fix_maxim_symbols,
}
for name, fix in jobs.items():
    pdf = SRC / name
    text = tidy(pdftotext(pdf))
    if fix: text = fix(text)
    header = (f"# {pdf.stem.replace('_', ' ')}\n\n"
              f"Source: `sensors/{name}` (text re-extracted for RAG; see INDEX.md)\n\n")
    (OUT / f"{pdf.stem}.md").write_text(header + text, encoding="utf-8")
    print(f"{OUT / (pdf.stem + '.md')}: {len(text.split())} words")
