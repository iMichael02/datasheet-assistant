"""Read-only MCP tools over the datasheet corpus (security model from the Lab 4 notebook)."""
import json
import os
import pathlib
import re
import secrets

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pypdf import PdfReader
from starlette.responses import JSONResponse

DATA = pathlib.Path("/data")
RAG_TEXT = DATA / "rag_text"             # cleaned text for PDFs pypdf can't read (step 4.5)

MCP_KEY = os.environ["MCP_API_KEY"]
if len(MCP_KEY) < 32:
    raise ValueError("Generate a separate MCP key with secrets.token_urlsafe(32).")

mcp = FastMCP(
    "Datasheets", stateless_http=True, json_response=True,
    transport_security=TransportSecuritySettings(          # wrong Host -> 421, wrong Origin -> 403
        enable_dns_rebinding_protection=True,
        allowed_hosts=os.environ.get(
            "MCP_ALLOWED_HOSTS", "127.0.0.1:*,localhost:*,datasheet-mcp:8000"
        ).split(","),
        allowed_origins=["http://127.0.0.1:*", "http://localhost:*"],
    ),
)


def _docs():
    return sorted(DATA.rglob("*.pdf"))   # recurses into sensors/ and instruments/

def _pages(pdf: pathlib.Path) -> list[str]:
    """Page texts of a datasheet: the cleaned rag_text/<stem>.md if it exists
    (pages separated by '---' lines, so page numbers still match the PDF), else pypdf."""
    fixed = RAG_TEXT / f"{pdf.stem}.md"
    if fixed.exists():
        pages = fixed.read_text(encoding="utf-8").split("\n---\n")
        return [p for p in pages if p.strip()]   # drop the empty part after the last page break
    return [page.extract_text() or "" for page in PdfReader(pdf).pages]

@mcp.tool()
def list_components() -> list[dict]:
    """List every datasheet available (file name, page count)."""
    return [{"file": p.name, "pages": len(PdfReader(p).pages)} for p in _docs()]

@mcp.tool()
def search_datasheet(component: str, query: str, max_hits: int = 5) -> list[dict]:
    """Search one component's datasheet for a keyword (e.g. 'supply voltage'); returns page + snippet."""
    hits = []
    for p in _docs():
        if component.lower() not in p.name.lower():
            continue
        for i, text in enumerate(_pages(p), 1):
            idx = text.lower().find(query.lower())
            if idx >= 0:
                hits.append({"file": p.name, "page": i, "snippet": text[max(0, idx-200): idx+400]})
            if len(hits) >= max_hits:
                return hits
    return hits

# ---------- curated specs (mcp/specs.json, values checked against the cited pages) ----------
SPECS = json.loads(pathlib.Path(__file__).with_name("specs.json").read_text(encoding="utf-8"))["components"]

PARAM_ALIASES = {   # what users/LLMs type -> canonical parameter names used in specs.json
    "supply_voltage": ["vdd", "vcc", "voltage", "supply", "power supply", "operating voltage"],
    "supply_current": ["current", "consumption", "current consumption", "power consumption", "idd"],
    "temperature_range": ["temperature range", "operating temperature", "temp range"],
    "temperature_accuracy": ["temperature accuracy", "temp accuracy"],
    "temperature_resolution": ["resolution", "temperature resolution"],
    "humidity_range": ["humidity range", "rh range"],
    "humidity_accuracy": ["humidity accuracy", "rh accuracy"],
    "humidity_resolution": ["humidity resolution", "rh resolution"],
    "pressure_range": ["pressure range", "measurement range"],
    "pressure_accuracy": ["pressure accuracy", "absolute accuracy", "absolute pressure accuracy"],
    "pressure_accuracy_relative": ["relative accuracy", "relative pressure accuracy"],
    "i2c_address": ["address", "i2c address", "slave address"],
    "interface": ["bus", "protocol", "communication"],
    "conversion_time": ["conversion time", "measuring time", "measurement time"],
    "sampling_period": ["sampling period", "read interval", "sampling interval"],
    "startup_time": ["startup time", "power up time"],
    "cable_length": ["cable length", "wire length", "transmission distance"],
    "altitude_resolution": ["altitude resolution"],
    "bandwidth": ["analog bandwidth"],
    "sample_rate": ["sampling rate", "sample rate"],
    "memory_depth": ["record length", "memory", "memory depth"],
    "input_impedance": ["impedance", "input impedance"],
    "vertical_sensitivity": ["volts/div", "vertical sensitivity", "vertical range"],
    "adc_resolution": ["adc", "adc resolution", "vertical resolution"],
    "max_input_voltage": ["maximum input voltage", "max input", "input voltage"],
}
TO_COMMON_UNIT = {"kPa": ("hPa", 10), "hPa": ("hPa", 1),
                  "nA": ("µA", 0.001), "µA": ("µA", 1), "mA": ("µA", 1000)}

def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())

def _component(name: str) -> str | None:
    """Canonical component name for a part number or alias ('DHT22' -> 'AM2302')."""
    q = _norm(name)
    keys = [(c, _norm(k)) for c, v in SPECS.items() for k in [c, *v["aliases"]]]
    for c, k in keys:
        if q == k:
            return c
    for c, k in keys:                       # 'MAX31855KASA+' or 'BMP280 module' still match
        if len(k) >= 4 and (k in q or q in k):
            return c
    return None

def _parameters(parameter: str) -> set[str]:
    """Canonical parameter names matching what was asked ('accuracy' -> every *_accuracy)."""
    q = _norm(parameter)
    exact = {p for p, al in PARAM_ALIASES.items() if q == _norm(p) or q in map(_norm, al)}
    if exact:
        return exact
    return {p for p, al in PARAM_ALIASES.items()
            if q and (q in _norm(p) or any(q in _norm(a) for a in al))}

@mcp.tool()
def get_spec(component: str, parameter: str) -> dict:
    """Get a verified specification of one component, with datasheet file and page.
    component: part number or alias (e.g. 'BMP280', 'DHT22', 'DS1102E').
    parameter: e.g. 'supply_voltage', 'temperature_accuracy', 'pressure_range', 'i2c_address',
    'conversion_time' (free text like 'voltage' or 'accuracy' also works).
    Several entries can come back (different conditions or documents): report all of them with
    their conditions. min/typ/max are numbers in 'unit'; 'pm': true means they are ± tolerances.
    If source is 'search', there is no curated value: quote the snippet and say it is unverified."""
    name = _component(component)
    if name is None:
        return {"error": f"unknown component '{component}'", "known_components": sorted(SPECS)}
    comp = SPECS[name]
    extra = {"note": comp["note"]} if "note" in comp else {}
    wanted = _parameters(parameter)
    rows = [s for s in comp["specs"] if s["parameter"] in wanted]
    if rows:
        return {"component": name, "source": "curated", "specs": rows, **extra}
    return {"component": name, "source": "search",
            "available_parameters": sorted({s["parameter"] for s in comp["specs"]}),
            "hits": search_datasheet(name, parameter.replace("_", " "), max_hits=3), **extra}

@mcp.tool()
def compare_sensors(parameter: str, components: list[str] | None = None) -> dict:
    """Compare one parameter across several components (e.g. ['BMP180', 'BMP280', 'MPL3115A2'],
    'pressure_accuracy'). Leave components empty to compare every part that has the parameter
    (e.g. 'humidity_accuracy' across all humidity sensors). Only curated values are compared;
    parts without one are listed in 'missing'. When units differ (hPa vs kPa, nA/µA/mA),
    each row also gets 'common' values in a shared unit."""
    names = components or [c for c, v in SPECS.items()
                           if any(s["parameter"] in _parameters(parameter) for s in v["specs"])]
    rows, missing = [], []
    for c in names:
        r = get_spec(c, parameter)
        if r.get("source") == "curated":
            rows += [{"component": r["component"], **s} for s in r["specs"]]
        else:
            missing.append({"component": c, "reason": r.get("note") or r.get("error")
                            or "no curated value (use search_datasheet)"})
    if len({row["unit"] for row in rows}) > 1:
        for row in rows:
            if row["unit"] in TO_COMMON_UNIT:
                unit, f = TO_COMMON_UNIT[row["unit"]]
                row["common"] = {k: round(row[k] * f, 6) for k in ("min", "typ", "max")
                                 if row[k] is not None} | {"unit": unit}
    return {"parameter": parameter, "rows": rows, "missing": missing}

class RequireBearer:
    """A simple private-lab bearer gate, not an OAuth authorization server."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            supplied = headers.get(b"authorization", b"")
            expected = ("Bearer " + MCP_KEY).encode()
            if not secrets.compare_digest(supplied, expected):
                response = JSONResponse({"error": "Unauthorized"}, status_code=401,
                                        headers={"WWW-Authenticate": "Bearer"})
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


# Wrapping the whole ASGI app preserves its lifespan and MCP session manager.
# Run with: python -m uvicorn server:app --host 0.0.0.0 --port 8000 --no-access-log
app = RequireBearer(mcp.streamable_http_app())
