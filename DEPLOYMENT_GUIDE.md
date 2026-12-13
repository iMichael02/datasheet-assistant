# Deployment Guide: Technical Datasheet Assistant on the EPF Kluster2 VM

This guide turns the course labs (`references/`) into a step-by-step plan for deploying the
**Technical Manual & Datasheet Assistant** (see `CLAUDE.md`) on your university VM.

Here is which lab each technology comes from and what it does in this project:

| Technology                            | Source                             | Role in this project                        |
| ------------------------------------- | ---------------------------------- | ------------------------------------------- |
| Proxmox + cloud-init VM               | Lab 1                              | Hosting (virtualized, on premise)           |
| Guacamole + SSH gateway               | Lab 1                              | Admin access to the VM                      |
| Docker / Docker Compose               | Lab 1, 4, 5                        | Runs every service                          |
| Ollama (local CPU + shared EPF GPU)   | Lab 1, 5                           | Serves the LLMs                             |
| Open WebUI                            | Lab 1                              | Chat front-end, users, RAG, tools           |
| System prompt / Ollama Modelfile      | Lab 2                              | Baseline "pre-prompting" assistant          |
| `OLLAMA_DEBUG` / logs                 | Lab 2                              | Debugging and measuring context use         |
| RAG (Knowledge, embeddings, chunking) | Lab 4 (Medium article + OWUI docs) | Ground answers in the datasheets            |
| Open WebUI Tools (Python)             | Lab 4                              | Deterministic calculations and lookups      |
| MCP server (FastMCP, Streamable HTTP) | Lab 4                              | Exposes datasheet tools to the LLM          |
| n8n AI agent + webhook                | Lab 5                              | Multi-step troubleshooting workflow         |
| LoRA / QLoRA fine-tuning              | Lab 4 (Medium article)             | Optional comparison, trained **off the VM** |

---

## 0. Architecture

```
                 https://k2vm-XXX.mde.epf.fr  (EPF proxy, TLS, routes ports 80/443 only)
                                  │
                         ┌────────▼────────┐  VM 192.168.2.XXX (sandbox)
                         │  nginx :80      │
                         └───┬─────────┬───┘
                    /        │         │  /n8n/
              ┌──────────────▼──┐   ┌──▼───────────┐
              │  open-webui     │   │  n8n :5678   │
              │  :8080          │──►│  (agent +    │
              │  RAG, Tools     │   │   webhook)   │
              └──┬───────────┬──┘   └──────┬───────┘
                 │           │ MCP         │
     ┌───────────▼──┐  ┌─────▼──────────┐  │
     │ ollama :11434│  │ datasheet-mcp  │◄─┘ (optional)
     │ (local CPU)  │  │ :8000/mcp      │
     └──────────────┘  └────────────────┘
                 └── also: EPF GPU Ollama  https://locallm.mtp.epf.fr/ollama  (API key)
                                           or http://10.3.50.48:11434 (lab GPU)
```

**Key constraint:** only ports 80/443 of your VM are reachable from outside. Everything that
a browser must reach (Open WebUI, n8n editor, n8n webhooks) has to go through **one port-80
reverse proxy**. Internal services (Ollama, MCP) talk to each other over the Docker network and
are never published.

---

## 1. Create (or reuse) the VM

> If your Lab 1 VM (`chatbot-…`, `k2vm-51`) still works, you can reuse it. Then skip to step 2
> and check the notes about the existing native Ollama service.

1. Go to <https://kluster2.mde.epf.fr>. Log in with your Microsoft EPF account (realm `portal.azure.com`).
2. Right-click `vm-ubuntu-server-24-04-cloudinit-docker-template` and choose **Clone**.
    - **VM ID:** the free ID closest to 100.
    - **Name:** `chatbot-YOURNAME1-YOURNAME2` (required, or the VM gets deleted).
3. Open the **Cloud-Init** tab. Set **User** and **Password**, then click **Regenerate image**.
4. Open the **Hardware** tab. Set up to **8 GB RAM** and **4 cores** (ask the teacher if you need more).
   Set CPU type to **host**, which gave about 9 tokens/s instead of fewer in your Lab 1 tests.
   Changing hardware requires a full shutdown and start, not a reboot.
5. Start the VM. In the **Console** tab, run `ip a` and note the IP (`192.168.2.XXX` or
   `10.3.54.XXX`). Your public URL is `https://k2vm-XXX.mde.epf.fr`, where XXX is the last octet.
6. Delete any test VMs you no longer use.

## 2. Access the VM

- **Daily use:** go to <https://vm.mde.epf.fr> (Azure SSO), open the gateway connection, then run
  `ssh <user>@<vm-ip>`. Check the prompt to see which machine you are on (`restricted@gateway`
  is the gateway).
- **Always work inside `tmux` or `screen`.** The SSH session dies when the network drops:
    ```bash
    tmux new -s chatbot      # later: tmux attach -t chatbot
    ```
- To copy files from your laptop (datasheets, code), use Git. Push from your laptop and
  `git clone` on the VM. Guacamole clipboard paste is not practical for many files.

## 3. Prepare the system

```bash
sudo apt update && sudo apt upgrade -y          # apt proxy is pre-configured in the template
sudo apt install -y git tmux htop python3-venv poppler-utils
sudo adduser $USER docker                       # then log out / back in
docker version
```

**Docker client/daemon API mismatch.** `docker version` must answer for both Client and
Server without an error. There are two opposite errors:

- `client version 1.52 is too new. Maximum supported API version is 1.43` (Lab 2, before
  upgrading): the daemon is older than the client. `apt upgrade` above normally fixes it. If you
  can't upgrade, use `export DOCKER_API_VERSION=1.43` as a temporary workaround.
- `client version 1.43 is too old. Minimum supported API version is 1.44`: the daemon has been
  upgraded (Docker Engine 29 requires API ≥ 1.44), but the old workaround is still set. Remove it:

```bash
unset DOCKER_API_VERSION
sed -i '/DOCKER_API_VERSION/d' ~/.bashrc
docker version            # Client and Server both answer, no error
```

**If you reuse the Lab 1 VM:** Ollama runs there as a native systemd service on
`0.0.0.0:11434`. Choose one setup:

- (a) keep it and point containers to `http://host.docker.internal:11434`, using the
  `extra_hosts` line shown below; or
- (b) stop it (`sudo systemctl disable --now ollama`) and use the containerized Ollama from
  the compose file. **(b) is recommended** because the whole stack then lives in one file.

## 4. Project layout on the VM

```
~/datasheet-assistant/
├── docker-compose.yml
├── .env                      # secrets — never commit
├── nginx/default.conf
├── modelfiles/Modelfile.datasheet
├── data/datasheets/          # the PDFs from Industrial-DataSheets/
├── mcp/                      # MCP server (step 9)
│   ├── Dockerfile
│   ├── requirements.txt
│   └── server.py
├── owui-tools/               # Open WebUI tool code (step 9)
├── eval/                     # question set + results (step 12)
└── n8n/workflows/            # exported workflow JSON (step 10)
```

```bash
mkdir -p ~/datasheet-assistant/{nginx,modelfiles,data/datasheets,mcp,owui-tools,eval,n8n/workflows}
```

### Clean the corpus first (do this on your laptop)

The quality of RAG answers depends mostly on what goes into the index. Duplicates, misleading
names and wrong metadata all end up as bad citations or mixed-up answers.

#### 4.1 What is actually in `Industrial-DataSheets/`

I checked each file's text and metadata:

| Original file                                                                | Real content                                                           | Pages | Notes                                                    |
| ---------------------------------------------------------------------------- | ---------------------------------------------------------------------- | ----- | -------------------------------------------------------- |
| `1893_datasheet.pdf`                                                         | Freescale/NXP **MPL3115A2** altimeter (pressure/altitude/temp)         | 42    | The name says nothing about the part                     |
| `1899_HTU21D.pdf`                                                            | **HTU21D(F)** humidity + temperature                                   | 21    |                                                          |
| `BST-BMP180-DS000-09.pdf`                                                    | Bosch **BMP180** pressure sensor                                       | 28    | PDF title metadata is "Lorem ipsum"                      |
| `BST-BMP280-DS001-11.pdf`                                                    | Bosch **BMP280** pressure sensor, rev 1.14                             | 49    | PDF title metadata wrongly says "BMA150 data sheet"      |
| `DHT22.pdf`                                                                  | Aosong **AM2303** module (not DHT22!)                                  | 7     | Misleading name                                          |
| `Digital+humidity+…AM2302.pdf`                                               | Aosong **AM2302 = DHT22**                                              | 5     | This is the real DHT22 datasheet                         |
| `Digital+humidity+…AM2303.pdf`                                               | Aosong **AM2303** sensor                                               | 5     | Overlaps with `DHT22.pdf`                                |
| `DS18B20.pdf`                                                                | Maxim **DS18B20** 1-Wire thermometer                                   | 22    |                                                          |
| `hdc1008.pdf`                                                                | TI **HDC1008** humidity + temperature                                  | 28    |                                                          |
| `MAX31855.pdf`                                                               | Maxim **MAX31855** thermocouple-to-digital converter                   | 13    |                                                          |
| `SLHT5.pdf`                                                                  | Sonbest **SLHT5** temperature/humidity sensor                          | 2     | Very short, translated from Chinese, little data         |
| `tmp006ug.pdf`                                                               | TI **TMP006** IR thermopile sensor, _user guide_                       | 12    | User guide, not the datasheet                            |
| `Data+Sheet+DS1000E.pdf`                                                     | **Rigol DS1000E/D** oscilloscope datasheet                             | 7     | Instrument, not a sensor                                 |
| `Users Guide DS1000E.pdf`                                                    | **Rigol DS1000E/D** user guide                                         | 166   | About 25% of all corpus text                             |
| `out.html`, `out2.html`, `out3.html`, `out4.html`, `toto.html`, `toto2.html` | **All six are the BMP280 datasheet**, extracted to HTML by Apache Tika | (49)  | Duplicates. Only `toto.html` keeps tables (33 `<table>`) |
| `Sources.txt`                                                                | A Google search URL (Adafruit CDN)                                     | –     | Provenance only, not knowledge                           |

All PDFs have a text layer (no scans), so OCR is not needed.

#### 4.2 Cleaning rules

1. **Remove duplicates.** Drop all six HTML files, since the BMP280 PDF is already there. If
   duplicates stay, a BMP280 question retrieves up to 7 copies of the same chunk, pushes every
   other document out of the top-K, and wastes the small context window.
    - Optional experiment: keep `toto.html` **instead of** the BMP280 PDF, and compare answers
      to table questions (e.g. "BMP280 absolute accuracy at 25 °C"). This is a good point for the
      report on "content extraction".
2. **Rename files** as `Manufacturer_Part_type_doctype.pdf`. Open WebUI shows file names in
   citations, and the MCP `component` filter matches on the name. Names should be ASCII, with no
   spaces or `+`.
3. **Fix the DHT22/AM2302/AM2303 confusion.** Students will ask about the "DHT22", and the file
   called `DHT22.pdf` describes the AM2303. Rename it as shown below and record in `INDEX.md`
   that DHT22 = AM2302.
4. **Keep `Sources.txt` out of the index.** Move it to `data/SOURCES.md` together with the
   original URLs, for traceability in the report.
5. **Consider two Knowledge collections:** _Sensors_ (11 docs) and _Instruments_ (Rigol
   oscilloscope, 2 docs). The 166-page Rigol guide is about a quarter of the text and otherwise
   dominates retrieval for generic words like "trigger", "voltage" or "range".
6. **Write `INDEX.md`.** It is a short "map" of the corpus. Upload it as a document too, because
   it answers "which sensors measure humidity?" type questions that no single datasheet answers.

#### 4.3 Script to build the clean corpus

Run this from the project root on your laptop:

```bash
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
```

(Optionally strip the wrong PDF titles with `exiftool -Title= file.pdf`, or set correct ones.
Some extractors use the metadata title as the document name.)

#### 4.4 `data/datasheets/INDEX.md` (template)

```markdown
# Datasheet corpus index

| Part                        | Aliases | Manufacturer     | Type                            | Measures       | Interface         | File                                       |
| --------------------------- | ------- | ---------------- | ------------------------------- | -------------- | ----------------- | ------------------------------------------ |
| AM2302                      | DHT22   | Aosong           | Humidity/temperature sensor     | RH, T          | single-wire       | Aosong*AM2302_DHT22*...                    |
| AM2303                      | –       | Aosong           | Humidity/temperature sensor     | RH, T          | single-wire       | Aosong*AM2303*... (2 docs)                 |
| BMP180                      | –       | Bosch            | Barometric pressure             | P, T           | I2C               | Bosch*BMP180*...                           |
| BMP280                      | –       | Bosch            | Barometric pressure             | P, T           | I2C / SPI         | Bosch*BMP280*...                           |
| DS18B20                     | –       | Maxim            | Digital thermometer             | T              | 1-Wire            | Maxim*DS18B20*...                          |
| HDC1008                     | –       | TI               | Humidity/temperature            | RH, T          | I2C               | TI*HDC1008*...                             |
| HTU21D(F)                   | –       | TE / Meas. Spec. | Humidity/temperature            | RH, T          | I2C               | TE*HTU21D*...                              |
| MAX31855                    | –       | Maxim            | Thermocouple converter (K-type) | T              | SPI               | Maxim*MAX31855*...                         |
| MPL3115A2                   | –       | Freescale/NXP    | Altimeter / pressure            | P, altitude, T | I2C               | NXP*MPL3115A2*...                          |
| SLHT5                       | –       | Sonbest          | Humidity/temperature            | RH, T          | 2-wire (DATA/SCK) | Sonbest*SLHT5*...                          |
| TMP006                      | –       | TI               | IR thermopile (contactless)     | T              | I2C               | TI*TMP006*... (user guide)                 |
| DS1052E/DS1102E (DS1000E/D) | –       | Rigol            | Digital oscilloscope            | –              | USB               | Rigol*DS1000E*... (datasheet + user guide) |
```

Fill in the details (supply voltage, ranges) yourself from the datasheets, **checking each
value**. This table is also the seed for the MCP `specs.json` and for your evaluation questions.

#### 4.5 Check extraction quality before indexing

Datasheet values live in tables, and those break most easily. Spot-check 2–3 tables:

```bash
pdftotext -layout data/datasheets/sensors/Bosch_BMP280_pressure_datasheet.pdf - | grep -n -A15 -i "absolute accuracy"
```

If the rows come out scrambled, they will be scrambled in RAG too. That is the reason to try
Tika or Docling extraction in step 8.

**Results (done on 2026-12-03).** Open WebUI's default PDF loader is **pypdf**, not `pdftotext`,
so the whole corpus was tested with pypdf 7.2 (compared with `pdftotext -layout` and pdfplumber):

| Check | Result |
|---|---|
| Spec tables: BMP180 p.6, BMP280 p.8, MPL3115A2 p.5, DS18B20 resolution table, MAX31855 p.2 | **pypdf keeps each row together** (condition + value + unit on one line). Good for RAG. `pdftotext -layout` scrambles the Bosch tables, and pdfplumber splits merged cells. |
| Scanned / empty pages | None. Every page has a text layer; a few near-empty pages are just figures or tables of contents. |
| **Aosong AM2302 / AM2303 (3 PDFs)** | **Broken with pypdf:** about 95 % of output lines hold one or two characters ("Y / o / ur / s / p / e / c…"), so words like "Power supply" never appear. Embeddings and BM25 are useless on it. `pdftotext -layout` extracts these files correctly. |
| **Maxim MAX31855** | Symbol-font bug in every extractor: **°C → "NC"** (168×), **µA → "FA"**, **µV → "FV"**. A search for "°C" misses all of these. (The 777 "�" characters are only a decorative footer line and are harmless.) |
| Other 10 PDFs | OK (°C, ±, µ extracted correctly). |

**Fix applied:** `fix_extraction.py` (project root) writes clean Markdown versions of the 4
problem files to `data/datasheets/rag_text/`:
- Aosong files: re-extracted with `pdftotext -layout`, with the repeated sales-contact footer removed.
- MAX31855: `NC`→`°C`, `FA`→`µA`, `FV`→`µV`. The `DNC` (Do Not Connect) pin label is kept.
- Every page starts with a header such as `[Maxim MAX31855 thermocouple datasheet, page 4 of 13]`.

```bash
python3 fix_extraction.py      # re-run if the PDFs change
```

**Rule for step 8:** upload these 4 `.md` files **instead of** the matching PDFs. The PDFs stay in
`sensors/` for humans and for the MCP server. Don't upload both versions, or the duplicate
chunks crowd other documents out of the top-K.

### Upload the datasheets to the VM

The VM sits in a sandbox network that only Guacamole can reach, so plain `scp` from your laptop
does not work. The VM **does** have outbound internet (`apt`, `docker pull` and `ollama pull`
work). The options below go from most to least recommended.

**Option A: Git (recommended).** This one route ships the corpus, the compose file and the code.

1. On your laptop, put the project (with `data/`) in a **private** GitHub/GitLab repository.
   The PDFs are only about 11 MB, so Git LFS is not needed. Make sure `.gitignore` contains
   `.env`.
    ```bash
    cd ~/Documents/EPF/Gen-AI/vm-project
    git init && echo ".env" >> .gitignore
    git add . && git commit -m "Initial project with cleaned datasheet corpus"
    git remote add origin git@github.com:<you>/datasheet-assistant.git && git push -u origin main
    ```
2. On the VM (through Guacamole), clone over HTTPS with a **fine-grained personal access
   token** (read-only, this repository only) as the password:
    ```bash
    git clone https://github.com/<you>/datasheet-assistant.git ~/datasheet-assistant
    ls ~/datasheet-assistant/data/datasheets/*/
    ```
    Later updates are just `git pull`. If you type the token, Guacamole paste is
    CTRL+ALT+SHIFT → clipboard panel.

**Option B: Download directly on the VM from the original source.** Several files came from the
Adafruit CDN (`Sources.txt`), e.g.:

```bash
cd ~/datasheet-assistant/data/datasheets
wget https://cdn-shop.adafruit.com/datasheets/1893_datasheet.pdf
```

This only works where you know the exact URL, and you then have to run the cleaning/rename
script on the VM. It is fine as a fallback, but it is less reproducible than Git.

**Option C: Upload through the Open WebUI web page.** This covers RAG only.
In **Workspace → Knowledge → your collection → +**, upload the cleaned PDFs straight from your
laptop's browser through `https://k2vm-XXX.mde.epf.fr`. This is the fastest way to get RAG
working, but the files then live only inside the `open-webui` Docker volume. The MCP server
(step 10) needs them on the VM's disk, so you would still have to copy them out:

```bash
docker exec open-webui ls /app/backend/data/uploads
docker cp open-webui:/app/backend/data/uploads ~/datasheet-assistant/data/uploads_from_owui
```

Uploaded files get UUID prefixes, so use Option A for the canonical copy.

After any of these, check that the files arrived intact:

```bash
cd ~/datasheet-assistant && find data/datasheets -name '*.pdf' | wc -l   # expect 14
sha256sum data/datasheets/*/*.pdf    # compare with the same command on your laptop
```

Then, in **step 8**, create the Knowledge collection(s) from `data/datasheets/sensors` and
`data/datasheets/instruments` (+ `INDEX.md`). In **step 10**, the MCP container mounts
`./data/datasheets` read-only; its `_docs()` uses `DATA.rglob("*.pdf")` so it finds the PDFs
inside the sub-folders.

## 5. Docker Compose stack

`.env` (run `chmod 600 .env`):

```dotenv
PUBLIC_URL=https://k2vm-XXX.mde.epf.fr
WEBUI_SECRET_KEY=<openssl rand -hex 32>
LLM_API_KEY=<course key for locallm.mtp.epf.fr>
MCP_API_KEY=<openssl rand -hex 32>
N8N_WEBHOOK_KEY=<openssl rand -hex 24>   # step 11, n8n Header Auth
```

`docker-compose.yml`:

```yaml
services:
    ollama:
        image: ollama/ollama:latest
        container_name: ollama
        restart: unless-stopped
        volumes: [ollama:/root/.ollama, ./modelfiles:/modelfiles:ro]
        environment:
            - OLLAMA_KEEP_ALIVE=30m # avoid 5-min unload seen in Lab 2
            # - OLLAMA_DEBUG=1               # turn on when debugging (Lab 2)

    open-webui:
        image: ghcr.io/open-webui/open-webui:main # official image; the Lab 1 mirror backplane/open-webui has no tags left
        container_name: open-webui
        restart: unless-stopped
        depends_on: [ollama]
        volumes: [open-webui:/app/backend/data]
        environment:
            - OLLAMA_BASE_URL=http://ollama:11434
            - WEBUI_URL=${PUBLIC_URL}
            - WEBUI_SECRET_KEY=${WEBUI_SECRET_KEY}
            - ENABLE_SIGNUP=false # after you create the admin account
        # extra_hosts: ["host.docker.internal:host-gateway"]   # only for native Ollama, option 3(a)

    n8n:
        image: docker.n8n.io/n8nio/n8n
        container_name: n8n
        restart: unless-stopped
        volumes: [n8n_data:/home/node/.n8n]
        environment:
            - N8N_ENFORCE_SETTINGS_FILE_PERMISSIONS=true
            - N8N_RUNNERS_ENABLED=true
            - N8N_PROXY_HOPS=1
            - N8N_PATH=/n8n/
            - N8N_EDITOR_BASE_URL=${PUBLIC_URL}/n8n/
            - WEBHOOK_URL=${PUBLIC_URL}/n8n/
            - GENERIC_TIMEZONE=Europe/Paris

    datasheet-mcp:
        build: ./mcp
        container_name: datasheet-mcp
        restart: unless-stopped
        volumes: [./data/datasheets:/data:ro]
        environment:
            - MCP_API_KEY=${MCP_API_KEY}
            - MCP_ALLOWED_HOSTS=127.0.0.1:*,localhost:*,datasheet-mcp:8000
        # no "ports:" on purpose: only reachable inside the Docker network

    nginx:
        image: nginx:stable
        container_name: nginx
        restart: unless-stopped
        ports: ["80:80"]
        volumes: [./nginx/default.conf:/etc/nginx/conf.d/default.conf:ro]
        depends_on: [open-webui, n8n]

volumes: { ollama: {}, open-webui: {}, n8n_data: {} }
```

`nginx/default.conf` (Open WebUI needs WebSockets; uploads need a large body size):

```nginx
map $http_upgrade $connection_upgrade { default upgrade; '' close; }

server {
    listen 80;
    client_max_body_size 100M;

    location /n8n/ {
        proxy_pass http://n8n:5678/;      # trailing slash: strips /n8n/ (n8n serves its files at /)
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $connection_upgrade;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto https;
        proxy_buffering off;
        proxy_read_timeout 600s;          # agent workflows on CPU can take minutes
    }

    location / {
        proxy_pass http://open-webui:8080;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $connection_upgrade;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;
        proxy_read_timeout 600s;          # CPU inference is slow
    }
}
```

Start the stack and check it:

```bash
cd ~/datasheet-assistant
docker compose config --quiet && docker compose up -d --build
docker compose ps
docker compose logs --tail 30 open-webui
curl -I http://localhost/                    # expect 200 from Open WebUI
```

Then open `https://k2vm-XXX.mde.epf.fr`. **Create the admin account immediately.** The first
user to sign up becomes admin. Then set `ENABLE_SIGNUP=false` and run `docker compose up -d`.

> If n8n under `/n8n/` gives trouble, use this fallback: briefly change nginx `location /` to
> point to n8n while you build workflows, or ask the teacher for a second routed port. Webhooks
> called by Open WebUI **from inside the VM** can always use `http://n8n:5678/...` directly.

## 6. Models

You use up to three Ollama backends. Each one has a job:

| Backend | URL (as seen from Open WebUI / n8n) | Auth | Used for |
|---|---|---|---|
| Local CPU Ollama (container from step 5) | `http://ollama:11434` | none (Docker network only) | embeddings for RAG, the `datasheet-bot` Modelfile baseline, offline fallback |
| Shared EPF GPU Ollama | `https://locallm.mtp.epf.fr/ollama` | `LLM_API_KEY` | `gemma4:26b`, the large chat model for demos and the evaluation runs |
| Lab GPU node (Lab 5) | `http://10.3.50.48:11434` | none (EPF network only) | the n8n agent (step 11) |

### 6.1 Choose the local models (8 GB RAM, 4 cores)

| Model | Disk (approx.) | Role | Why |
|---|---|---|---|
| `llama3.2:3b` | ~2 GB | chat, base of `datasheet-bot` | Used in Labs 1, 2 and 5; supports tool calling; ~2.4 GiB RAM when loaded (Lab 2 logs) |
| `qwen2.5:3b` | ~2 GB | second chat model to compare | also supports tool calling; often better at tables and numbers |
| `nomic-embed-text` | ~0.3 GB | embedding model for RAG | small, fast on CPU, 8k-token input |

Do **not** run 7B+ models on the VM. With Open WebUI (~1 GB+), n8n and the OS also in RAM, a
7B model (~4.7 GB at Q4 plus its context) leaves almost nothing free and answers at a few
tokens/s. Use the GPU server (`gemma4:26b`) for anything larger than 3B.

### 6.2 Pull and check the local models

```bash
cd ~/datasheet-assistant
docker exec ollama ollama pull llama3.2:3b
docker exec ollama ollama pull qwen2.5:3b
docker exec ollama ollama pull nomic-embed-text
docker exec ollama ollama list                       # the 3 models and their size

# capabilities: chat models must show "tools", nomic-embed-text must show "embedding"
docker exec ollama ollama show llama3.2:3b | sed -n '/Capabilities/,/^$/p'
docker exec ollama ollama show nomic-embed-text | sed -n '/Capabilities/,/^$/p'

# Open WebUI must reach Ollama through the Docker network
docker exec open-webui curl -s http://ollama:11434/api/tags | grep -o '"name": *"[^"]*"'
docker exec open-webui curl -s http://ollama:11434/api/embed \
  -d '{"model":"nomic-embed-text","input":"BMP280 supply voltage"}' | head -c 120; echo
```

Then run a first timed question:

```bash
docker exec -it ollama ollama run llama3.2:3b --verbose "What is the I2C address of the BMP280?"
docker exec ollama ollama ps        # loaded model, RAM size, 100% CPU, and how long it stays loaded
```

`--verbose` prints `load duration`, `prompt eval rate` and `eval rate` (tokens/s). The first run
includes loading the model from disk, so run it twice and keep the second, "warm" figure. Write
the answer down too. The model has no datasheet yet, so this is your **"no context"
baseline** (the correct answer is 0x76 with SDO → GND, or 0x77 with SDO → VDDIO; BMP280
datasheet p. 28).

Two settings from Lab 2 matter here:
- **Keep-alive:** Ollama unloads an idle model after 5 minutes, so the next question waits for
  a reload. `OLLAMA_KEEP_ALIVE=30m` in `docker-compose.yml` avoids this during tests.
- **Context window:** the default is 4096 tokens (Lab 2 logs). RAG adds about 5 chunks of
  ~1000 characters plus the system prompt, so step 7 raises `num_ctx` to 8192. More context uses
  more RAM. Check `ollama ps` after the change.

### 6.3 Connect the shared EPF GPU server

1. Test the key from the VM first. This also lists the models your key can use:

   ```bash
   source ~/datasheet-assistant/.env
   curl -s -H "Authorization: Bearer $LLM_API_KEY" \
     https://locallm.mtp.epf.fr/ollama/api/tags | grep -o '"name": *"[^"]*"'
   ```

   Expected output: `"name":"gemma4:26b"`. It is currently the only model the course key can
   use. `{"detail":"Not authenticated"}` or `401` means the key is missing or wrong. A timeout
   means the VM can't reach the server.

   > **The server moved:** the Lab 1 address `locallm.mde.epf.fr` is replaced for good by
   > `locallm.mtp.epf.fr`. The root `https://locallm.mtp.epf.fr/` is an Open WebUI web page, and
   > the Ollama API is under **`/ollama`**. Always use `https://locallm.mtp.epf.fr/ollama`.
2. In Open WebUI go to **Admin Settings → Connections → Ollama API → +**:
   - URL `https://locallm.mtp.epf.fr/ollama`, with no `/api` or `/v1` (Lab 1), and not the
     bare root URL.
   - API key: the value of `LLM_API_KEY` **without** `Bearer ` (Open WebUI adds it).
   - **Prefix ID** (optional): `gpu`. Open WebUI merges same-named models from different
     connections and sends each request to either one. `gemma4:26b` has no local namesake, so
     there is no clash today. The prefix only matters if the server later adds a model you also
     run locally.
   - Save, then refresh the page. `gemma4:26b` (or `gpu.gemma4:26b`) appears in the model picker
     next to the local models.
3. Check that `gemma4:26b` supports tools, since steps 9–11 need it. Use the **exact** name
   from step 1, because any other name returns `403 {"detail":"Model not found"}`:

   ```bash
   # the Content-Type header is required: the server is an Open WebUI proxy that only reads JSON bodies
   curl -s -H "Authorization: Bearer $LLM_API_KEY" -H "Content-Type: application/json" \
     https://locallm.mtp.epf.fr/ollama/api/show -d '{"model":"gemma4:26b"}' \
     | grep -o '"capabilities": *\[[^]]*\]'
   ```

   Look for `"tools"` in the list. If nothing is printed, run it once without the `grep` to see
   the error. If the answer has no `capabilities` field, test a tool call directly:

   ```bash
   curl -s -H "Authorization: Bearer $LLM_API_KEY" -H "Content-Type: application/json" \
     https://locallm.mtp.epf.fr/ollama/api/chat -d '{"model":"gemma4:26b","stream":false,
     "messages":[{"role":"user","content":"What is the weather in Paris?"}],
     "tools":[{"type":"function","function":{"name":"get_weather","description":"Get weather",
     "parameters":{"type":"object","properties":{"city":{"type":"string"}},"required":["city"]}}}]}' \
     | grep -o '"tool_calls"\|does not support tools'
   ```

   The first call can be slow if the server has to load the 26B model first. If `gemma4:26b`
   does **not** support tools, keep it for the "model only", Modelfile-style and RAG
   comparisons, and use `llama3.2:3b` / `qwen2.5:3b` for the tool and MCP steps (9–10).

4. You cannot `ollama create` on the shared server, so the step 7 Modelfile only works locally.
   Instead, create **Workspace → Models → +** named **"Datasheet Assistant (GPU)"** with base
   model `gemma4:26b`. Paste the **same system prompt** as `Modelfile.datasheet` and set
   **temperature 0.1** and **num_ctx 8192** under Advanced Params. Both backends then follow the
   same instructions and stay comparable in step 12.
5. The key lives in Open WebUI's database once saved. It stays in `.env` only for the `curl`
   tests. Never put it in `docker-compose.yml` or in the repo.

**Lab GPU node for n8n (step 11):** `curl -s http://10.3.50.48:11434/api/tags | grep -o '"name": *"[^"]*"'`.
It needs no key but only answers inside the EPF network. In n8n it goes in the Ollama
credential (Lab 5).

### 6.4 Where the embedding model runs

In **Admin Settings → Documents** (step 8), set the embedding engine to Ollama with URL
`http://ollama:11434` and model `nomic-embed-text`. Keep embeddings **local**. The index then
doesn't depend on the shared server being up, and nothing leaves the VM while indexing. If you
ever change the embedding model, re-index the whole Knowledge collection. Vectors from two
different embedding models cannot be compared.

### 6.5 Measure each backend (for the report)

Ask the same 3 questions on each backend and model, in a **new chat** each time. The answers
are verified in `mcp/specs.json`:

| # | Question | Expected answer (source) |
|---|---|---|
| Q1 | What is the I²C address of the BMP280? | 0x76 (SDO → GND) or 0x77 (SDO → VDDIO), p. 28 |
| Q2 | What is the DS18B20 accuracy between −10 °C and +85 °C? | ±0.5 °C, p. 19 |
| Q3 | What supply voltage does the DHT22 need? | 3.3–5.5 V DC (p. 1); the p. 5 table gives max 6 V |

Fill in one row per backend and model:

| Backend | Model | RAM used (`docker stats --no-stream ollama`) | Cold / warm time to answer | Tokens/s | Q1 / Q2 / Q3 correct? |
|---|---|---|---|---|---|
| CPU | llama3.2:3b | | | | |
| CPU | qwen2.5:3b | | | | |
| GPU | gemma4:26b | – (remote server) | | | |

For tokens/s, use `--verbose` locally. In Open WebUI, hover the **ⓘ** under an answer (it shows
`response_token/s`, as in your Lab 1 report). These no-RAG rows are the "model only" baseline
that step 12 compares with Modelfile, RAG and tools.

### 6.6 Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `model requires more system memory` | Another model is still loaded: `docker exec ollama ollama stop <model>`, or use a smaller model / the GPU |
| First answer takes 30 s or more, the next ones are fast | Model loading from disk. Normal; keep-alive keeps it loaded afterwards |
| No GPU models in the picker | Old `locallm.mde.epf.fr` URL, URL without `/ollama` or with `/api` / `/v1`, key with `Bearer `, or the server is unreachable. Re-run the `curl` test in 6.3 |
| `403 {"detail":"Model not found"}` from the GPU server | The model name isn't one your key can use (e.g. `llama3.2:3b`). Use the exact name from `/api/tags`: `gemma4:26b` |
| Same model answers fast then slow at random | Same name on both connections, merged by Open WebUI. Set a Prefix ID (6.3) |
| `client version … is too new` / `is too old` from `docker` | Client/daemon API mismatch, or a leftover `DOCKER_API_VERSION`. See step 3 |
| Tool calls ignored, or printed as JSON | The model lacks the `tools` capability (`ollama show`), or it doesn't produce real tool calls in native mode. Try another model, or Function Calling = Legacy (see below) |
| The answer is raw JSON such as `{"type":"function","name":"get_config","parameters":{…}}` | Function Calling *Default* (= native) sends Open WebUI's built-in tools, and `llama3.2:3b` prints an invented call. Set Function Calling to **Legacy**. See below |

**Raw JSON function calls instead of answers (seen with `llama3.2:3b`): cause confirmed.**
In this Open WebUI version, Function Calling **Default = native mode**, and the old
prompt-based mode is called **Legacy**. In native mode, Open WebUI sends its own built-in tools
(notes, memory, knowledge search…) with **every** request, even when no tool is ticked on the
model or switched on in the chat. `llama3.2:3b` then tries to call a tool, often one it invents
(`get_config`, `ds18b20_accuracy`). It writes the call as JSON text that Ollama doesn't
recognise as a tool call, so nothing runs and the JSON appears as the answer. Asking the same
question in the terminal (`docker exec -it ollama ollama run llama3.2:3b "…"`), where no tools
are sent, gives a normal plain-text answer.

**Fix for the "model only" baseline (6.5) and the Modelfile baseline (step 7):**
- **Chat Controls → Function Calling** (sliders icon): **Legacy**. With no tools enabled,
  Legacy sends no tools, so the model answers in plain text.
- To make it permanent for a model: **Admin Panel → Settings → Models → \<model\> → Advanced
  Params → Function Calling: Legacy**. On the same page, the **Builtin Tools** row (Time &
  Calculation, Ask User, Memory, …) lists the tools native mode sends. Untick them all for the
  baselines.
- Use a **new chat for every question**. Otherwise one JSON reply makes the model copy that
  format for the following questions.

When you add real tools (steps 9–10), choose the mode per model. Test it with a question that
needs a tool:
- **Native** (Default): the cleanest path, and needed for MCP tool traces. Use it with models
  that return real tool calls, e.g. try `qwen2.5:3b` and `gemma4:26b`.
- **Legacy:** Open WebUI first asks the model in a separate prompt which tool to use, then
  runs it. It is slower but more forgiving, so use it for `llama3.2:3b` if native mode prints
  JSON again.

In the 6.5 table, count such a reply as **incorrect** (no usable value). It is a good
"model only" failure to quote in the report, next to invented values such as "the DHT22 needs
3.3 V" (the datasheet says 3.3–5.5 V DC, p. 1).

## 7. Baseline: system prompt / Modelfile (Lab 2)

Create `modelfiles/Modelfile.datasheet`:

```
FROM llama3.2:3b
PARAMETER temperature 0.1
PARAMETER num_ctx 8192
SYSTEM """You are DatasheetBot, a technical assistant for the electronic parts and sensors used at EPF
(DHT22/AM2302/AM2303, DS18B20, BMP180, BMP280, HTU21D, HDC1008, SHT/SLHT5, MAX31855, TMP006,
Rigol DS1000E oscilloscope, ...).
Rules:
1. Answer only from the provided datasheet context. Quote the value WITH its unit and conditions
   (supply voltage, temperature, min/typ/max).
2. Always cite the source document (and page/section if available).
3. If the information is not in the context, say "Not found in the available datasheets" — never guess.
4. Never compute numbers mentally: use the calculation tool when it is available.
5. For wiring/troubleshooting, give numbered steps and mention safety limits (absolute maximum ratings).
6. Be concise. Use tables when comparing parts."""
```

```bash
docker exec -it ollama ollama create datasheet-bot -f /modelfiles/Modelfile.datasheet
```

This model is the **"pre-prompting only" baseline**. Evaluate it before adding RAG (step 12).
Lab 2 showed that small models still invent numbers, so rule 4 and the tools below matter.

## 8. RAG on the datasheets (Lab 4)

RAG = Retrieval-Augmented Generation. Open WebUI splits every uploaded document into **chunks**,
turns each chunk into a vector with the **embedding model**, and stores the vectors in its
built-in vector database. For each question, it retrieves the most relevant chunks (**Top-K**)
and pastes them into the prompt with a **RAG template**. The model then answers from these
chunks and cites them. Every setting below changes what the model sees, so they are the "custom
RAG parameters" Lab 4 asks you to explore.

> Menu names move a little between Open WebUI versions. Everything below is under
> **Admin Panel → Settings → Documents** unless another location is given.

### 8.1 Configure the document pipeline (Admin Panel → Settings → Documents)

Start with this **baseline configuration (config A)**. Write it down exactly. Step 12 compares
it with variants.

| Setting | Value (config A) | Why |
|---|---|---|
| **Content Extraction Engine** | *Default* | It is `pypdf`, which keeps the spec-table rows intact (step 4.5). The 4 PDFs that break it are replaced by `rag_text/` files |
| PDF Extract Images (OCR) | off | No scanned pages in the corpus (step 4.5); OCR only costs time |
| **Text Splitter** | *Default* (character) | Chunk size is then in characters |
| **Chunk Size** | **1000** | A spec-table row with its conditions is 200–600 characters, so 1000 keeps a row and its header together |
| **Chunk Overlap** | **200** | A table that crosses a chunk border still appears whole in one of the two chunks |
| **Embedding Model Engine** | *Ollama*, URL `http://ollama:11434` | Embeddings stay local (6.4) |
| **Embedding Model** | `nomic-embed-text` | Pulled in 6.2 |
| **Hybrid Search** | **on** | BM25 keyword search finds exact part numbers ("BMP280", "0x76") that vectors miss |
| Reranking Model | empty for config A | The default reranker runs inside the Open WebUI container and needs about 1–2 GB RAM. Try it in config D (8.6) if `docker stats` shows room |
| **Top K** | **5** | With Hybrid Search on, these are the candidates **per search**: 5 from vectors + 5 from BM25, so up to 10 different chunks |
| **Top K Reranker** | **10** (default) | How many candidates are kept for the prompt. 10 keeps them all, so BM25 matches on part numbers are never dropped. Up to 10 × 1000 characters ≈ 2600 tokens, which fits in `num_ctx 8192`. Only used with Hybrid Search on |
| Relevance Threshold | 0 | Don't filter yet. Raise it later if irrelevant chunks show up |
| **Full Text Threshold (Characters)** | **0** | Files shorter than the threshold skip chunking and go into the prompt whole. At the default 50000, 11 of the 15 files (≈ 230,000 characters, ≈ 58k tokens) would bypass retrieval and overflow `num_ctx 8192`. `0` = always use retrieval |
| Full Text Threshold Type | *Default (Character)* | Only matters when the threshold isn't 0 |
| **Always Use Full Text** | **off** | Sends whole documents regardless of size. Older versions call it *Full Context Mode* |
| RAG Template | default | Optional improvement in 8.5 |

Click **Save**. Chunk and extraction settings apply to files processed **after** the change.
To apply new values to files already uploaded, use **Reindex Knowledge Base Vectors** at the
bottom of the Documents page. If the retrieved chunks don't change, delete the collection and
upload again (8.2).

> **Never mix embedding models.** If you change the embedding model, reindex everything:
> vectors from two models can't be compared, and retrieval silently returns nonsense.

**One more switch, on another page:** **Admin Panel → Settings → Interface → Tasks →
Retrieval Query Generation: off**, then **Save**. (The *Interface* tab in your personal
Settings is a different page and doesn't have it. If your version has no switch, set
`ENABLE_RETRIEVAL_QUERY_GENERATION=false` in the `open-webui` environment of
`docker-compose.yml`; a value already saved in the database can override it.)

This does **not** turn off RAG. It only removes the step before the search:

| Step | Query generation on | Query generation off (config A) |
|---|---|---|
| 1. Search queries | The task model rewrites the message into 1–3 queries, **or decides no search is needed** | The message itself is the query |
| 2. Retrieve | Hybrid search in the collection | same |
| 3. Prompt | RAG template + chunks + question | same |
| 4. Answer | from the chunks | same |

With it on, the task model sometimes skipped the search: R7 was then answered from training
data, with no references and without the RAG template (8.4). With it off, every question is
searched. The cost: follow-ups such as "And its accuracy?" are searched as written, so they
should name the part again. Config H (8.6) measures this trade-off.

### 8.2 Create the Knowledge collection and upload the files

**Workspace → Knowledge → +** → name `Industrial Datasheets`, description "EPF sensor
datasheets and the Rigol DS1000E oscilloscope", and visibility **Private** (or your group). Then
drag in exactly these **15 files** from your laptop's copy of `data/datasheets/`:

| Folder | Files to upload | Count |
|---|---|---|
| `sensors/` | `Bosch_BMP180_pressure_datasheet.pdf`, `Bosch_BMP280_pressure_datasheet.pdf`, `Maxim_DS18B20_temperature_datasheet.pdf`, `NXP_MPL3115A2_altimeter_datasheet.pdf`, `Sonbest_SLHT5_humidity_temperature_datasheet.pdf`, `TE_HTU21D_humidity_temperature_datasheet.pdf`, `TI_HDC1008_humidity_temperature_datasheet.pdf`, `TI_TMP006_IR_temperature_user_guide.pdf` | 8 |
| `instruments/` | `Rigol_DS1000E_oscilloscope_datasheet.pdf`, `Rigol_DS1000E_oscilloscope_user_guide.pdf` | 2 |
| `rag_text/` | `Aosong_AM2302_DHT22_humidity_temperature_datasheet.md`, `Aosong_AM2303_humidity_temperature_datasheet.md`, `Aosong_AM2303_module_datasheet.md`, `Maxim_MAX31855_thermocouple_datasheet.md` | 4 |
| `data/datasheets/` | `INDEX.md` | 1 |

**Do not upload** the 3 Aosong PDFs or the MAX31855 PDF. Their text extracts as one character
per line or with broken symbols (step 4.5), and duplicates of the same document compete for the
Top-K slots. The `.md` replacements carry the same content in clean text.

Wait until every file shows as processed (no spinner), then open 2–3 of them in the collection
and read the extracted text. Check, for example, that BMP280 p. 8 shows `±1.7 hPa` next to
`−20 … 0 °C`, and that the MAX31855 file says `°C`, not `NC`.

`INDEX.md` matters for questions that span several parts ("Which sensors measure humidity?",
"Which parts share I²C address 0x40?"). No single datasheet answers these.

**Page headers in `rag_text/`:** every page of the 4 `.md` files starts with a line like
`[Maxim MAX31855 thermocouple datasheet, page 4 of 13]`, so each chunk names its part and page and
citations show the page. It also improves retrieval: in a local test it moved the chunk to 7th (vector) and 1st (keyword). Without the header, the MAX31855 conversion-time
chunk (R4) ranked 10th in vector search, behind the DS18B20 "conversion time" chunks, and the bot
answered "Not found". If you uploaded older copies of these files (without headers), delete them
from the collection and upload the new ones. The MCP server still splits pages on `---` (the header is just one extra line
per page), so its page numbers stay the same.

### 8.3 Create the RAG model

**Workspace → Models → +**:

| Field | Local model | GPU model |
|---|---|---|
| Name | **Datasheet Assistant** | **Datasheet Assistant (GPU)** (extends the 6.3 model) |
| Base model | `datasheet-bot` (step 7) | `gemma4:26b` |
| System prompt | empty: `datasheet-bot` already has it | same text as `Modelfile.datasheet` |
| Knowledge | `Industrial Datasheets` | `Industrial Datasheets` |
| Features (older versions: *Capabilities*) | **Citations** on. Code Interpreter, Web Search, Image Generation, Vision **off** (File Upload may stay on) | same (Vision only if you need images) |
| **Builtin Tools** | **untick all** (Time & Calculation, Ask User, Memory, …) for the RAG baseline | same |
| Tools / Skills | None (tools come in steps 9–10) | None |
| Advanced Params | Function Calling **Legacy** (6.6), temperature 0.1 | Function Calling **Legacy**, temperature 0.1, `num_ctx` 8192 |

**Builtin Tools** are the Open WebUI tools that native function calling sends with every request
(6.6). Unticking them keeps the baseline clean in either mode. With Function Calling
**Legacy**, the retrieved chunks are always inserted into the prompt (classic RAG). In native
mode, some versions let the model search the Knowledge collection through a built-in tool instead,
and a 3B model often doesn't call it, so it answers without datasheet context.

Attaching the collection to the model makes **every** chat with it use RAG. Alternatively,
type `#` in a chat to attach the collection to one message only, which is useful to compare
with and without RAG on the same model.

### 8.4 Test retrieval and answers

Ask each question in a **new chat** with *Datasheet Assistant*. Then click the citation under
the answer and check **which chunk was retrieved**: a wrong answer with the right chunk is a
model problem, while a wrong chunk is a retrieval problem. All expected answers are verified in
`mcp/specs.json`.

| # | Question | Expected answer (source) | Tests |
|---|---|---|---|
| R1 | What is the supply voltage range of the BMP280? | VDD 1.71–3.6 V, VDDIO 1.2–3.6 V (p. 7) | table retrieval |
| R2 | What is the DS18B20 accuracy between −10 °C and +85 °C? | ±0.5 °C (p. 19) | value + condition |
| R3 | What supply voltage does the DHT22 need? | 3.3–5.5 V DC (p. 1); p. 5 table: max 6 V | alias DHT22 → AM2302, `rag_text` file |
| R4 | What is the MAX31855 conversion time? | typ 70 ms, max 100 ms (p. 4) | `rag_text` file, fixed symbols |
| R5 | What is the bandwidth of the Rigol DS1052E? | 50 MHz (datasheet p. 3) | instrument docs, model variants |
| R6 | Which sensors can I use on the same I²C bus as an HTU21D? | HTU21D is 0x40: BMP180 (0x77), BMP280 (0x76/0x77) and MPL3115A2 (0x60) can share the bus; HDC1008 only at 0x41–0x43 (clashes at ADR0 = ADR1 = GND) | multi-document, `INDEX.md` §5 |
| R7 | What is the supply voltage of the TMP006? | "Not found in the available datasheets" (only the user guide is in the corpus) | refusal instead of guessing |

Record, for each question, whether the right document was retrieved and whether the answer
was correct and cited. These rows are the "RAG" configuration in step 12.

**Observed results for R4–R7 (keep them in the report):** for R4 and R5, with Top K 10, the right chunks
are retrieved for both questions, yet `datasheet-bot` (llama3.2:3b) answers wrong, while
*Datasheet Assistant (GPU)* (`gemma4:26b`) answers correctly from the same chunks.

- **R4:** the MAX31855 page 4 chunk (`tCONV … 70 100 ms`) is cited, but the 3B model quotes
  the BMP280 "Table 13: measurement time" values (5.5–37.5 ms) and the HDC1008 "wait for DRDYn"
  sentence. Among ~10 timing tables from different parts, it cannot tell which source names
  the asked part.
- **R5:** the Rigol datasheet is cited (second in the list; the order doesn't matter, all cited
  chunks are in the prompt), but the 3B model answers 100 MHz. Every source lists 100 MHz first
  ("100MHz maximum bandwidth" on p. 1, "100MHz (DS1102E) 50MHz (DS1052E)" on p. 4), and the
  model takes the first number instead of the one for the DS1052E.
- **R6 (before `INDEX.md` §5 existed):** the 3B model found nothing and the GPU model answered
  only "any I²C sensor whose address is not 0x40". The addresses were spread over separate
  datasheets and one sentence in the pitfalls list, which ranked far down in vector search (246th in a local test).
  `INDEX.md` now has a §5 table of every I²C address with "can share a bus with" columns; in a
  local test that chunk ranks 1st in both vector and keyword search. Re-upload `INDEX.md` and
  re-run R6.
- **R7 (default RAG template):** both models invented a value instead of refusing. The 3B model
  said "3.3 V" and Open WebUI listed the TMP006 user guide as its source. That list shows what
  was *retrieved*, not proof: the user guide has no supply voltage at all. The GPU model gave a
  range from its training data with no source. The default template allows this ("answer from
  your own knowledge if you can"). Re-run R7 with the strict template (8.5); a correct answer is
  exactly "Not found in the available datasheets."
- **R7 (strict template):** still no change at first. The GPU answer had no references because
  Retrieval Query Generation was on and the task model decided no search was needed, so no
  chunks and no template reached the model. With **Retrieval Query Generation off** (8.1), the
  GPU model searches, cites the TMP006 user guide and refuses: **correct**.

For R4 and R5, retrieval works and the failures are the small model's: count them as
**retrieved, answer wrong** for the CPU model and **correct** for the GPU model. R7 is a
**hallucination** for both models with query generation on; with it off, the GPU model refuses correctly. R6 was a
corpus gap: the only chunk with the clash (the pitfalls list) was most likely not retrieved.
Count the first run as **not retrieved** for both models. The fixes to compare
(stricter template, reranker, Top K Reranker 5) are in 8.5 and 8.7.

### 8.5 Optional: a stricter RAG template

The default template already asks the model to cite sources, but it also says *"If the sources
don't contain the answer, say so, then answer from your own knowledge if you can."* That
contradicts the "Not found" rule of the system prompt (step 7) and invites guesses such as
quoting another part's table (R4) or the wrong model variant (R5).

In **Admin Panel → Settings → Documents → RAG Template**, replace the whole field with:

```
Answer the user's message using the sources inside <context> below. They were retrieved automatically for this conversation and may be incomplete or irrelevant.

Cite a source directly after each statement it supports, using its id in square brackets: "The warranty covers parts for two years [1]." For several sources, write [1][2]. Use only ids that appear in the context. A <source> tag with nothing inside it labels the material just above it.

Rules for datasheet answers:
- Quote every value with its unit and its test conditions (supply voltage, temperature, min/typ/max).
- Name the document (and page if visible) each value comes from.
- Use a value only if its source document is about the part asked for; ignore tables from other parts.
- When a value is listed per model variant (e.g. "100MHz (DS1102E) 50MHz (DS1052E)"), give only the value for the exact model asked.
- If the context does not contain the answer, reply exactly: "Not found in the available datasheets." Do not answer from your own knowledge.

If the context is unrelated to the message, ignore it. Reply in the user's language, and don't reproduce the <context> or <source> tags.

<context>
{{CONTEXT}}
</context>
```

Changes from the default: the "Rules for datasheet answers" block is new, and the "answer from
your own knowledge" sentence is replaced by the last rule. `{{CONTEXT}}` and the citation
instructions are unchanged. To undo, clear the field and save: Open WebUI falls back to its
default template.

The template is global, so it applies to every model, CPU and GPU. Re-run R1–R7 in new chats
(R7 checks that the refusal still works) and record the runs as their own configuration,
"A + strict template", because it changes the prompt.

### 8.6 Experiment with the parameters (for the report)

Change **one parameter at a time**, reindex if needed, and re-run R1–R7:

| Config | Change from A | What you learn |
|---|---|---|
| A | baseline (8.1) | reference |
| B | Chunk Size 500 / Overlap 100 | Do smaller chunks cut tables apart? |
| C | Hybrid Search **off** | How much BM25 helps for part numbers and addresses |
| D | Reranker on (default model), Top K 10 → Top K Reranker 5 | Better ranking with fewer chunks vs RAM and latency (`docker stats`) |
| E | Content Extraction = **Apache Tika** | Does another extractor change the table text? |
| F | Top K Reranker 3 / 5 (Top K 5) | Fewer chunks in the prompt: less noise, but are keyword matches lost? |
| G | Full Text Threshold 50000 (the default) | Whole short datasheets vs chunks: accuracy, latency and context overflow on the local model, compared with `gemma4:26b` |
| H | Retrieval Query Generation **on** (8.1) | Query rewriting: does it skip searches (R7) or fix follow-ups? Add the two-turn test below |

**Two-turn test for config H** (one chat, two messages, run with the switch on and off):

| Turn | Message | Expected |
|---|---|---|
| 1 | What is the supply voltage of the BMP280? | VDD 1.71–3.6 V, VDDIO 1.2–3.6 V (p. 7) |
| 2 | And its absolute pressure accuracy? | typ ±1.0 hPa (0…65 °C), ±1.7 hPa (−20…0 °C); the BMP280 chunk must be cited |

With the switch off, turn 2 is searched as "And its absolute pressure accuracy?", so other
sensors' accuracy tables can come back. With it on, the rewriter should search for
"BMP280 absolute pressure accuracy". Record for both: was the search skipped, which chunks
were cited, was the answer right.

For **config E**, add a Tika container to `docker-compose.yml`. The plain image is enough,
since there are no scanned pages. Check free disk space first (`df -h /`), because images are
large:

```yaml
    tika:
        image: apache/tika:latest
        container_name: tika
        restart: unless-stopped
        # no "ports:": only Open WebUI uses it, through the Docker network
```

Then `docker compose up -d tika`, set **Content Extraction Engine = Tika** with URL
`http://tika:9998`, and reindex. Docling (`docling-serve`) is a further option, but its image
needs several GB of disk. Skip it unless you have enlarged the VM disk (Proxmox → Hardware → Hard Disk → Resize).

### 8.7 Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Upload stays on the spinner or fails | Check `docker logs --tail 50 open-webui`. Common causes: Ollama not reachable from Open WebUI, or `nomic-embed-text` not pulled (6.2) |
| "413 Request Entity Too Large" | nginx body limit; `client_max_body_size 100M` must be in `nginx/default.conf` |
| Answer is fine but has no citation | Citations capability off on the model, or the collection isn't attached (8.3) |
| The right document is never retrieved for a part number | Hybrid Search off, or the part is only in a `rag_text` file that wasn't uploaded |
| Answers quote the Rigol user guide for unrelated questions | The 166-page guide dominates the vector space. Lower Top K Reranker, add the reranker (config D), or put the user guide in a separate collection |
| Retrieval got worse after changing settings | Files not reindexed, or the embedding model changed without a reindex (8.1) |
| A value that is in a `rag_text` file returns "Not found" (e.g. R4) | Old copies without page headers in the collection: replace them (8.2). Then check the "Searching knowledge for …" status: if the task model rewrote the question, turn off **Admin → Settings → Interface → Retrieval Query Generation**. Check that the cited chunks contain the value; if they do, set **num_ctx 8192** explicitly on the model |
| Right chunk cited, but the answer quotes another part's table (e.g. R4 gives BMP280 measurement times) | Model capacity: a 3B model mixes up chunks from different parts. Use the GPU model, or reduce distractors: reranker (config D), Top K Reranker 5, stricter template (8.5); compare them on R1–R7 |
| Answer has no references and ignores the "Not found" rule (e.g. R7 on the GPU model) | No retrieval ran, so the RAG template wasn't used: turn off **Retrieval Query Generation** (8.1) and check the knowledge is attached to the model (8.3) |
| Model replies with JSON function calls | Function Calling is still *Default*/native: set **Legacy** on the model (6.6) |

## 9. Open WebUI Tools (Lab 4, Exercise 2)

The system prompt (step 7, rule 4) says "Never compute numbers mentally: use the calculation
tool when it is available". This step provides that tool. An Open WebUI **Tool** is a Python
class that runs **inside the `open-webui` container**. Open WebUI reads each method's type
hints and docstring, turns them into a tool description for the model, and runs the method
when the model asks for it. This is the Lab 2 lesson in practice: let code calculate, let the
LLM explain.

Tool vs MCP (step 10): a Tool lives in Open WebUI and only Open WebUI can use it. An MCP server
is a separate service that any MCP host (Open WebUI, n8n, Claude…) can reuse.

### 9.1 The tool: `owui-tools/engineering_calc.py`

The file is in the repository. Each formula comes from a datasheet in the corpus, so the
results can be checked against the documents:

| Method | What it does | Source |
|---|---|---|
| `convert_units(value, from_unit, to_unit)` | °C/°F/K; Pa/hPa/mbar/kPa/bar/atm/mmHg/torr/psi/inHg; V/mV/µV; A/mA/µA/nA. Refuses mixed quantities (V → hPa) | standard factors |
| `pressure_to_altitude(pressure_hpa, sea_level_hpa=0)` | `44330 × (1 − (p/p0)^(1/5.255))`; `0` = the Valve default 1013.25 hPa | BMP180 §3.6 (p. 16) |
| `sea_level_pressure(pressure_hpa, altitude_m)` | `p0 = p / (1 − h/44330)^5.255` | BMP180 §3.7 (p. 17) |
| `dew_point(temp_c, rh_percent)` | Partial pressure and dew point formulas, A = 8.1332, B = 1762.39, C = 235.66 | HTU21D(F) p. 16 |
| `decode_max31855(raw_frame)` | Splits a 32-bit SPI frame: thermocouple D[31:18] (14-bit signed × 0.25 °C), fault D16, internal D[15:4] (12-bit signed × 0.0625 °C), SCV/SCG/OC (D2/D1/D0) | MAX31855 p. 10, Tables 2–5 |

Its structure follows the Open WebUI tool format:

```python
"""
title: Datasheet Engineering Calculator
version: 0.1.0
description: Deterministic calculations from the datasheet formulas ...
"""
from pydantic import BaseModel, Field

class Tools:
    class Valves(BaseModel):            # admin settings, editable in the UI (gear icon)
        SEA_LEVEL_HPA: float = Field(default=1013.25, description="Default p0 in hPa")
        DECIMALS: int = Field(default=2, description="Decimals in the results")

    def __init__(self):
        self.valves = self.Valves()

    def dew_point(self, temp_c: float, rh_percent: float) -> str:
        """
        Dew point temperature from air temperature and relative humidity, with the HTU21D(F)
        datasheet formula (p. 16, constants A = 8.1332, B = 1762.39, C = 235.66).
        :param temp_c: Air temperature in °C.
        :param rh_percent: Relative humidity in %RH (0-100).
        :return: The dew point in °C.
        """
        ...
```

Rules that make a tool usable by a small model:
- **Type hints on every parameter** (`float`, `str`, `int`). Open WebUI builds the JSON schema
  from them; without them the model gets no usable argument types.
- **The docstring is the prompt.** The first lines say *when* to use the method; the
  `:param` lines say which unit each argument is in. Vague docstrings mean wrong arguments.
- **Return a short string with the unit and the source** ("… °C (HTU21D(F) datasheet
  p. 16)"), so the model can quote it and cite it.
- **Return an error string instead of raising** ("Error: relative humidity must be between
  0 and 100 %RH"). The model reads it and can correct itself.
- Methods starting with `_` are helpers and are not shown to the model.

**Test it before pasting it** (on any machine with Python 3 and `pydantic`, e.g. inside the
container):

```bash
cd ~/datasheet-assistant
docker cp owui-tools/engineering_calc.py open-webui:/tmp/engineering_calc.py
docker exec -w /tmp open-webui python3 -c "
from engineering_calc import Tools; t = Tools()
print(t.convert_units(25, 'C', 'F'))
print(t.pressure_to_altitude(950))
print(t.dew_point(25, 60))
print(t.decode_max31855('0x01901900'))"
```

Expected: `77.0 F`, `540.42 m`, `16.72 °C`, and `thermocouple = 25.0 °C, internal (cold
junction) = 25.0 °C, fault bit D16 = 0` (the +25 °C rows of the MAX31855 Tables 4 and 5).

### 9.2 Install it in Open WebUI

1. Open the file in a browser on your laptop: GitHub → `owui-tools/engineering_calc.py` →
   **Raw**, and copy everything. (From the VM, `cat owui-tools/engineering_calc.py` and copy
   through the Guacamole clipboard also works.)
2. **Workspace → Tools → +** (*Create*). Paste the code over the template.
3. Name: `Datasheet Engineering Calculator`, ID: `engineering_calc`, description from the
   docstring. Click **Save**. Open WebUI imports the file now: a syntax or import error shows
   up here.
4. Optional: the **gear icon** (Valves) next to the tool sets `SEA_LEVEL_HPA` (today's local
   QNH for a better altitude) and `DECIMALS`.

> **Security:** a tool runs arbitrary Python with the rights of the `open-webui` container
> (network, files, environment variables such as API keys). Only admins can create tools.
> Read the code of any community tool before saving it, and leave access **Private**.

### 9.3 Enable it on the models

**Workspace → Models → edit → Tools:** tick **Datasheet Engineering Calculator**, then
**Save**. Do it on *Datasheet Assistant* and *Datasheet Assistant (GPU)*. Keep everything else
from 8.3: knowledge attached, the **Builtin Tools** switch off, so only your tool is sent.

Then choose **Function Calling** in Advanced Params, per model (background in 6.6):

| Model | Try first | If it fails |
|---|---|---|
| `gemma4:26b` (GPU) | **Native** (Default) | Legacy, if the server answers "does not support tools" |
| `qwen2.5:3b` | **Native** | Legacy |
| `datasheet-bot` / `llama3.2:3b` | **Legacy** (it printed JSON in native mode, 6.6) | try Native once with only this tool enabled, and record the result |

- **Native:** the model itself returns a tool call; Open WebUI runs it and sends the result
  back. One call per step, several in a row if needed (look up a value, then convert it).
- **Legacy:** before answering, Open WebUI asks the model in a separate prompt whether a tool
  is needed and with which arguments, runs it, and adds the result to the context. Slower, but
  works with models that can't produce tool calls.

### 9.4 Test the tool

New chat for every question. Expand the **tool trace** (native mode: a collapsible tool-call block above the
answer; legacy mode: the tool result appears among the sources) and check that the tool **actually
ran** with the right arguments. An answer with the right number but no trace was computed by
the model, which is exactly what this step should prevent.

| # | Question | Expected tool call | Expected answer |
|---|---|---|---|
| T1 | Convert 25 °C to °F | `convert_units(25, "C", "F")` | 77 °F |
| T2 | My BMP280 reads 950 hPa. What is my altitude? | `pressure_to_altitude(950)` | ≈ 540 m (p0 = 1013.25 hPa) |
| T3 | My sensor reads 950 hPa at 540 m. What is the sea-level pressure? | `sea_level_pressure(950, 540)` | ≈ 1013.2 hPa |
| T4 | The HTU21D reads 25 °C and 60 %RH. What is the dew point? | `dew_point(25, 60)` | ≈ 16.7 °C |
| T5 | Decode the MAX31855 frame 0x01901900 | `decode_max31855("0x01901900")` | thermocouple 25.0 °C, internal 25.0 °C, no fault |
| T6 | Decode the MAX31855 frame 0x64016491 | `decode_max31855("0x64016491")` | OC fault (open thermocouple): the temperature is not valid |
| T7 | What is the BMP280 maximum pressure in psi? | RAG finds 1100 hPa, then `convert_units(1100, "hPa", "psi")` | ≈ 15.95 psi, citing the BMP280 datasheet |
| T8 | What is the BMP280 I²C address? | **no** tool call | 0x76 / 0x77 from RAG (R-style question) |

T7 needs RAG **and** the tool in the same answer; T8 checks that the tool isn't called for
nothing. Run T1–T8 once more **with the tool disabled** in the chat (the **+**/tools menu
below the input box) to see what the model computes on its own. Small models often get T2–T4
wrong by mental arithmetic.

For the report, record per model and mode: tool called (yes/no), arguments correct, answer
correct, time. Example layout:

| Model / mode | T1 | T2 | T3 | T4 | T5 | T6 | T7 | T8 | Without tool: T2–T4 correct |
|---|---|---|---|---|---|---|---|---|---|
| gemma4:26b / Native | | | | | | | | | |
| qwen2.5:3b / Native | | | | | | | | | |
| datasheet-bot / Legacy | | | | | | | | | |

### 9.5 Community tools (Lab 4: "try 2-3 of them")

Browse <https://openwebui.com/tools> (linked from <https://docs.openwebui.com/features/plugin/tools/>)
and pick 2–3 that fit a datasheet assistant. Useful kinds:
- a **calculator / expression evaluator**: compare it with your own tool on T1–T4;
- a **web page / URL reader**: fetch a manufacturer page for a part that isn't in the
  corpus (e.g. the TMP006 datasheet, R7). Note in the report that answers then no longer
  come only from your documents;
- a **Wikipedia / search** tool, for background questions (what is a thermocouple type K?).

To install one: open it on the site → **Get** → enter your Open WebUI URL, or copy its code
into **Workspace → Tools → +**. **Read the code first** (see the security note in 9.2): check
which URLs it calls and whether it needs an API key in its Valves. Enable it per model like
your own tool, and record for each: what it does, which test question used it, and whether it
helped or added noise.

### 9.6 Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Save fails with an import or syntax error | Pasted only part of the file, or a non-Python character. Copy from **Raw** on GitHub |
| The tool isn't in the model's Tools list | Not saved, or saved under another user with access **Private** |
| The model answers without calling the tool | Tool not ticked on the model or switched off in the chat; or the model decided not to (common in Legacy with 3B models). Ask more directly ("use the calculator to …") and record it |
| Raw JSON instead of a result | Native mode with a model that can't produce tool calls: Legacy (6.6) |
| Tool called with wrong units (e.g. 95 for 950 hPa, or kPa as hPa) | Model error. The docstrings state the units; MPL3115A2 values are in kPa, so the model must convert first. Record it as a tool-argument error |
| "does not support tools" from the GPU server | The model has no `tools` capability there: Legacy for that model |
| Altitude off by tens of metres | p0 is 1013.25 hPa by default. Set the local sea-level pressure in the Valves or in the question |

## 10. MCP server for structured datasheet access (Lab 4, Exercises 3–7)

The MCP server exposes **read-only, typed tools** on top of the datasheet corpus. Pin the SDK as
in the lab (`mcp==1.27.2`; v2 uses different classes).

`mcp/requirements.txt`

```
mcp==1.27.2
httpx==0.28.1
uvicorn==0.41.0
pypdf==7.2.0
```

`mcp/specs.json` (already in the project, 126 specs for 12 components) holds the curated values
behind `get_spec` and `compare_sensors`. Each entry has `parameter`, `value`, numeric
`min`/`typ`/`max` + `unit`, `condition`, `file` and `page`, and each was checked against the cited
page on 2026-12-03. Where a datasheet contradicts itself, both values are kept (e.g. AM2302
supply voltage: 3.3–5.5 V on p. 1 vs 3.3/5/6 V on p. 5). TMP006 has no entries on purpose
(only its user guide is in the corpus). To add a value, add an entry with its page number. If
it is a new parameter name, also add it to `PARAM_ALIASES` in `server.py`.

`mcp/server.py`:

```python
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
```

Security follows the Lab 4 notebook (`Lab4_MCP_OpenWebUI.ipynb`, cells 25 and 33; kept locally, not in the repo).
`RequireBearer` wraps the whole ASGI app and answers **401** unless the header is exactly
`Authorization: Bearer <MCP_API_KEY>` (constant-time comparison). `TransportSecuritySettings`
answers **421** for a Host header not in `MCP_ALLOWED_HOSTS` (comma-separated) and **403** for a
browser Origin other than localhost. The server refuses to start without a key of at least 32
characters: generate it with `python3 -c "import secrets; print(secrets.token_urlsafe(32))"` (or
`openssl rand -hex 32`), and use a separate key, not the Open WebUI one. As in the lab, the
container runs as an unprivileged user (UID 10001) with `--no-access-log`. The datasheet files
must be world-readable (the default `644`/`755` permissions are fine).

`mcp/Dockerfile`

```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN useradd --uid 10001 --create-home student
COPY server.py specs.json ./
USER student
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
```

Test, then connect:

```bash
docker compose up -d --build datasheet-mcp
docker compose logs --tail 30 datasheet-mcp
# from the Open WebUI container: must be reachable via the Docker network
docker exec open-webui curl -s -o /dev/null -w "%{http_code}\n" http://datasheet-mcp:8000/mcp   # 401 = alive, key required
# with the key: list the tools (expect 200 and the 4 tool names)
source .env && docker exec open-webui curl -s http://datasheet-mcp:8000/mcp \
  -H "Authorization: Bearer $MCP_API_KEY" -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | grep -o '"name": *"[a-z_]*"'
```

- **Native MCP (recommended):** go to **Admin Settings → Integrations → External Tool Servers → +**. Set type **MCP Streamable HTTP**, URL `http://datasheet-mcp:8000/mcp`, Bearer auth with
  `MCP_API_KEY`, and ID `datasheets`.
- **Python bridge (lab comparison, Lab 4 Exercise 5):** the lab's `openwebui_tool.py` only
  calls the lab's tools (`list_my_chats`, `my_token_usage`), so it can't talk to this server
  as is. Use `owui-tools/datasheet_mcp_bridge.py`: the same code and security checks (owner
  check on `__user__`, personal key in User Valves, no raw errors forwarded), with methods for
  `list_components`, `search_datasheet`, `get_spec` and `compare_sensors`. It has no
  `requirements:` line, so saving it doesn't pip-install anything into Open WebUI. See 10.1.
- In a chat, expand the tool trace to prove the answer came from a real tool call. Take
  screenshots of the schema discovery, a 401 with a wrong key, and a successful call.
- Optional: also add Microsoft Learn MCP (`https://learn.microsoft.com/api/mcp`, Auth None) to
  show that you can reuse an existing server.

### 10.1 Install the Python bridge and set its Valves

1. **Check that Open WebUI has the MCP SDK v1** (the bridge imports it from the host):
   ```bash
   docker exec open-webui python -c "import importlib.metadata as m; print(m.version('mcp')); from mcp.client.streamable_http import streamable_http_client"
   ```
   A version and no error = OK. Current Open WebUI ships **MCP SDK v2** (e.g. 2.3.0), not the
   lab's 1.27.2. v2 breaks the lab bridge in two places: `streamable_http_client` yields 2 values
   instead of 3 ("not enough values to unpack"), and result fields are snake_case
   (`is_error`, `structured_content`, `server_info` instead of `isError`, `structuredContent`,
   `serverInfo`). The project bridge (v1.1.0) handles both SDK versions; the server side
   (`mcp==1.27.2` in `mcp/requirements.txt`) doesn't need to change, the protocol is the same. `ModuleNotFoundError` or `ImportError`: use native MCP only and note it; don't install
   or downgrade packages in the container.
2. **Get your Open WebUI user ID** (for `OWNER_ID`). Read it from the database, read-only:
   ```bash
   docker exec open-webui python -c "import sqlite3; c = sqlite3.connect('file:/app/backend/data/webui.db?mode=ro', uri=True); print(c.execute('select id, email, role from user').fetchall())"
   ```
   Copy the `id` next to your e-mail (a UUID such as `3f2a…`).
3. **Get the MCP key:** `grep '^MCP_API_KEY=' ~/datasheet-assistant/.env`. This is the
   key of the MCP server, never the Open WebUI API key or the GPU key.
4. **Import:** open GitHub → `owui-tools/datasheet_mcp_bridge.py` → **Raw**, copy it all,
   then **Workspace → Tools → +**, paste over the template, name it *Datasheets through MCP*,
   ID `datasheet_mcp_bridge`, **Save**. Keep its access **Private**.
5. **Admin Valves:** in **Workspace → Tools**, click the **gear icon** of the tool:
   - `MCP_URL` = `http://datasheet-mcp:8000/mcp` (the Docker service name, as reached from the
     `open-webui` container; it is in `MCP_ALLOWED_HOSTS`, otherwise the server answers 421)
   - `OWNER_ID` = the ID from step 2

   **Save**.
6. **User Valves (your key):** open a new chat, open the tools menu under the message box
   (**+** or the tools icon), switch **Datasheets through MCP** on, and click its **gear
   icon** to open the User Valves. Paste the key from step 3 into `MCP_API_KEY` and save.
   (Depending on the version, User Valves are also under **Settings → Tools**.)
7. **Test** with a tool-calling model and Function Calling **Native** (e.g. `gemma4:26b`, see
   9.3): *"Use get_spec to give the MAX31855 conversion time."* The tool trace must show a
   `get_spec` call returning typ 70 ms / max 100 ms, `sensors/Maxim_MAX31855_thermocouple_datasheet.pdf`, page 4.

| Answer / trace shows | Meaning |
|---|---|
| `This tool is restricted to its configured owner.` | `OWNER_ID` empty or not your ID (step 2) |
| `Set your MCP_API_KEY in this tool's user valves.` | User Valve not saved (step 6) |
| `MCP connection failed. …` | Catch-all: the model only gets this message. The bridge also prints the traceback to stderr, but Open WebUI may not pass it to `docker logs`. Common causes: wrong URL or key, network, or a bridge older than v1.1.0 (SDK v2 incompatibility). To see the real error, run the bridge's connection code by hand in the container (`docker exec -i open-webui python -`) with your key, and check `docker compose logs --tail 30 datasheet-mcp` |
| `The MCP tool failed. …` | The server ran the tool and it raised an error: see the server log |

Don't enable the bridge and the native MCP connection in the same chat: the model would see
every tool twice. For the comparison (Lab 4), ask the same question once with each and compare
the traces and numbers.

## 11. n8n troubleshooting agent (Lab 5)

Steps 8–10 answer **spec questions** ("what is the BMP280 supply voltage?"). This step adds a
**troubleshooting agent** for "it doesn't work" questions ("my DS18B20 always reads 85 °C").
It runs as an n8n workflow: a webhook receives the problem, an AI Agent uses the MCP datasheet
tools (step 10) to check the specs, and the answer is a numbered checklist with page
references. Open WebUI calls it through a small tool (11.6), so users stay in the chat.

```
Open WebUI ── tool troubleshoot_hardware ──► n8n Webhook ──► AI Agent ──► Respond to Webhook
  (model "Datasheet Troubleshooter")          (header key)     │  ├─ Ollama Chat Model
                                                                │  ├─ MCP Client Tool → datasheet-mcp
                                                                │  └─ Calculator
```

### 11.1 Open n8n

1. Open `https://k2vm-XXX.mde.epf.fr/n8n/` and create the **owner account** (first visit only).
2. **Empty page?** n8n serves its files at `/` and only writes `/n8n/` into its links
   (`N8N_PATH`), so nginx must strip the prefix: `proxy_pass http://n8n:5678/;` **with** the
   trailing slash (step 5). Check:
   ```bash
   js=$(curl -s http://localhost/n8n/ | grep -o 'assets/index-[^"]*\.js' | head -1)
   curl -s -o /dev/null -w "%{content_type}\n" "http://localhost/n8n/$js"   # text/javascript, not text/html
   ```
   After editing `nginx/default.conf`: `docker compose restart nginx`, then reload with
   Ctrl+Shift+R.
3. Optional: **Settings → Usage and plan → Enter activation key** for the free community
   license (no restart needed).

**Which URL for what.** nginx strips `/n8n`, so inside the Docker network n8n lives at `/`:

| From | Production webhook | Test webhook (while "Listen for test event" runs) |
|---|---|---|
| Browser / outside | `https://k2vm-XXX.mde.epf.fr/n8n/webhook/<path>` | `…/n8n/webhook-test/<path>` |
| VM shell (through nginx) | `http://localhost/n8n/webhook/<path>` | `http://localhost/n8n/webhook-test/<path>` |
| Open WebUI container | `http://n8n:5678/webhook/<path>` | `http://n8n:5678/webhook-test/<path>` |

### 11.2 Credentials

On a new instance, Overview shows only "Let's build your first automation" and no Credentials
tab. The simplest way is to create each credential **from inside its node** while building the
workflow (11.3): open the node → **Credential** dropdown → **Create new credential**. Use
**Build a workflow** on the start screen, not "Build an agent".

Secrets live in n8n credentials, not in nodes or environment variables: they are stored
encrypted and are **not** included when you export the workflow.

| Credential type | Name | Values |
|---|---|---|
| **Ollama** (default) | `Ollama GPU (course server)` | Base URL `https://locallm.mtp.epf.fr/ollama`, API Key = `LLM_API_KEY` from `.env` (without `Bearer `) |
| **Ollama** (comparison) | `Ollama local` | Base URL `http://ollama:11434`, API Key **empty** (no authentication). Not `localhost`: in the n8n container that is n8n itself |
| **Ollama** (optional) | `Ollama GPU (lab node)` | Base URL `http://10.3.50.48:11434` (Lab 5), API Key empty. List its models first: `curl -s http://10.3.50.48:11434/api/tags \| grep -o '"name": *"[^"]*"'` |
| **Bearer Auth** | `datasheet-mcp key` | the value of `MCP_API_KEY` from `.env` (without `Bearer `) |
| **Header Auth** | `webhook key` | Name `X-Webhook-Key`, Value = a new secret: `openssl rand -hex 24`. Also add it to `.env` as `N8N_WEBHOOK_KEY=…` for the `curl` tests |

Each key has one place: `LLM_API_KEY` in the Ollama GPU credential, `MCP_API_KEY` in the Bearer
credential, `N8N_WEBHOOK_KEY` in the Header Auth credential. If the Ollama credential test
fails: 401/403 = wrong key or pasted with `Bearer `; 404 or HTML = `/ollama` missing from the URL.

### 11.3 Build the workflow

**Overview → Create workflow**, name it **Datasheet Troubleshooter**. Add the nodes in this order:

**1. Webhook** (trigger)
- HTTP Method **POST**, Path **`datasheet-troubleshoot`**
- Authentication **Header Auth** → credential `webhook key`
- Respond **Using 'Respond to Webhook' Node**

The request body is `{"component": "DS18B20", "question": "always reads 85 °C"}`; in later nodes
it is `$json.body.component` and `$json.body.question`.

**2. AI Agent**
- Source for Prompt: **Define below**, Prompt (expression):
  ```
  Component: {{ $json.body.component || 'not given' }}
  Problem: {{ $json.body.question }}
  ```
- Options → **System Message**:
  ```
  You are DatasheetTroubleshooter, a hardware troubleshooting assistant for the sensors and
  instruments used at EPF (BMP180, BMP280, MPL3115A2, DS18B20, MAX31855, HTU21D, HDC1008,
  AM2302/DHT22, AM2303, SLHT5, TMP006, Rigol DS1000E).
  1. Identify the component. If it is not given, ask for it instead of guessing.
  2. Use the datasheet tools before answering: get_spec for supply voltage, interface,
     i2c_address, conversion_time, temperature_range; search_datasheet for symptoms, fault bits,
     timing and power-on values. Never state a value that no tool returned.
  3. Compare the symptom with what the datasheet says (voltage limits, address, timing, wiring).
  4. Answer with a numbered checklist, most likely cause first. Each step: what to check, the
     expected value with its unit, and the source (file and page).
  5. Mention safety limits when power or wiring is involved. If the datasheets don't cover the
     problem, say so.
  ```
- Options → Max Iterations: 10 (default).

**3. Ollama Chat Model** (the "Chat Model" slot under the agent)
- Credential `Ollama GPU (course server)`, model **`gemma4:26b`** (default). It made correct
  `get_spec` calls in step 10, and this agent has to chain several tool calls.
- For the CPU comparison in the report: credential `Ollama local` with `qwen2.5:3b` or
  `llama3.2:3b` (Lab 5 says it works with tools). Expect slower and less reliable runs.
- Options → Temperature **0.1**. Context length (if shown) **8192**: tool results are long JSON.

**4. MCP Client Tool** (the "Tool" slot)
- Endpoint **`http://datasheet-mcp:8000/mcp`** (the Docker service name; it is in
  `MCP_ALLOWED_HOSTS`, otherwise the server answers 421)
- Server Transport **HTTP Streamable**
- Authentication **Bearer Auth** → credential `datasheet-mcp key`
- Tools to Include **All** (`list_components`, `search_datasheet`, `get_spec`,
  `compare_sensors`)

**5. Calculator** (second tool): unit and margin arithmetic, e.g. "5 V is how much above the 3.6 V
maximum?". Lab 2 lesson: let code calculate.

**6. Respond to Webhook** (after the AI Agent)
- Respond With **JSON**, Response Body (expression):
  ```
  {{ { "answer": $json.output } }}
  ```

Click **Save**.

### 11.4 Test in n8n, then publish

1. **Test URL:** in the Webhook node click **Listen for test event**, then from the VM:
   ```bash
   cd ~/datasheet-assistant && source .env
   curl -s -X POST http://localhost/n8n/webhook-test/datasheet-troubleshoot \
     -H "Content-Type: application/json" -H "X-Webhook-Key: $N8N_WEBHOOK_KEY" \
     -d '{"component": "DS18B20", "question": "My DS18B20 always reads 85 °C."}'
   ```
   The canvas shows each node turning green. Open the **AI Agent** node: its log lists every
   tool call (e.g. `search_datasheet` with `"85"` or `"power-on"`) and the model's reasoning.
2. **Publish** the workflow (top right; older n8n versions: the **Active** toggle). Only then
   does the production URL `/webhook/…` answer. Repeat the `curl` with `/webhook/` instead of
   `/webhook-test/`.
3. A wrong key must fail: the same `curl` with `-H "X-Webhook-Key: wrong"` returns 403.

### 11.5 Test scenarios (for the report)

Expected checklist items, verified in the datasheets (`mcp/specs.json`, INDEX.md):

| # | `component` / `question` | The checklist should contain |
|---|---|---|
| N1 | DS18B20 / "always reads 85 °C" | 85 °C is the **power-on reset value** of the temperature register (p. 4): no conversion was completed. Send Convert T and wait up to **750 ms** at 12 bits (p. 8) before reading; check the power (3.0–5.5 V, p. 19) or parasite-power wiring |
| N2 | BMP280 / "no answer on I²C at address 0x77" | Address is **0x76 with SDO → GND, 0x77 with SDO → VDDIO** (p. 28): check SDO; VDD 1.71–3.6 V, VDDIO 1.2–3.6 V (p. 7); never 5 V |
| N3 | HTU21D / "powered it from the Arduino 5 V pin, readings are wrong" | Supply **1.5–3.6 V** (p. 3): 5 V is above the maximum, so use 3.3 V and suspect damage; I²C address 0x40 (p. 10); clash with an HDC1008 at 0x40 (INDEX.md §5) |
| N4 | MAX31855 / "bit D0 is set and the temperature is wrong" | D0 = **OC fault: thermocouple open** (p. 10), so the thermocouple value is invalid; check the T+/T− connections; D16 is the summary fault bit |
| N5 | DHT22 / "every second read fails" | AM2302 = DHT22; minimum **2 s** between reads (p. 5); supply 3.3–5.5 V (p. 1) |
| N6 | (no component) / "my sensor doesn't work" | The agent asks which component instead of guessing |

Record per scenario and model: tools called, correct root cause (yes/no), page references
correct, time (Executions list → duration).

### 11.6 Connect Open WebUI (Lab 5, Exercise 4)

The Lab 5 exercise reuses a tool from the previous lab and changes its URL. Here the tool is
`owui-tools/n8n_troubleshooter.py`: one method, `troubleshoot_hardware(component, question)`,
which POSTs to the webhook with the header key and returns `answer`. Error messages are short and
safe (wrong key, workflow not published, n8n down, timeout).

1. GitHub → `owui-tools/n8n_troubleshooter.py` → **Raw**, copy, **Workspace → Tools → +**,
   paste, **Save** (ID `n8n_troubleshooter`, access **Private**).
2. **Valves** (gear icon):
   - `N8N_WEBHOOK_URL` = `http://n8n:5678/webhook/datasheet-troubleshoot` (production URL,
     without `/n8n`; the public `https://…/n8n/webhook/…` also works but leaves and re-enters
     the VM)
   - `N8N_WEBHOOK_KEY` = the `N8N_WEBHOOK_KEY` value from `.env`
   - `TIMEOUT_S` = 300 (CPU agents need minutes)
3. Check the URL from the Open WebUI container:
   ```bash
   source .env && docker exec open-webui curl -s -X POST http://n8n:5678/webhook/datasheet-troubleshoot \
     -H "Content-Type: application/json" -H "X-Webhook-Key: $N8N_WEBHOOK_KEY" \
     -d '{"component": "BMP280", "question": "no answer on I2C at address 0x77"}'
   ```

### 11.7 Custom model "Datasheet Troubleshooter" (Lab 5, Exercise 5)

**Workspace → Models → +**:

| Field | Value |
|---|---|
| Name | **Datasheet Troubleshooter** |
| Base model | `gemma4:26b` (GPU, Native function calling) or `qwen2.5:3b`. The model only has to call the tool once; n8n does the work |
| System prompt | `For any hardware problem (no reading, wrong values, faults, wiring, power), call troubleshoot_hardware with the component and the user's description, then present its checklist unchanged with its page references. If the component is unknown, ask for it first.` |
| Tools | tick **Datasheet Troubleshooter (n8n)** (at the bottom of the model settings) |
| Knowledge | none: the agent gets its facts through MCP. Attach the collection only if you want to compare |
| Advanced Params | Function Calling **Native** (Legacy for `llama3.2:3b`, see 6.6); temperature 0.1 |

Ask N1–N6 in new chats. The trace shows the `troubleshoot_hardware` call; the n8n **Executions**
list shows the matching run with every agent step, which is the evidence for the report.

### 11.8 Lab 5 extras: example workflow and community workflows

- **Exercise 3:** import the workflow JSON from Lab 5 (**Overview → ⋯ → Import from File**),
  run it, and note what it does and which of its ideas you reused (e.g. chat trigger, memory).
- **"Time to experiment":** try 2–3 community workflows from <https://n8n.io/workflows/>
  (search "Ollama", "MCP", "RAG"). Ideas for this project: a chat trigger with memory for
  multi-turn troubleshooting, or a scheduled workflow that re-runs the R1–R7 test questions
  (step 12) and writes the answers to a file.

### 11.9 Export the workflow

Workflow menu **⋯ → Download** gives a JSON file. Credentials are referenced by name and ID
only, but check before committing:

```bash
grep -i -n -E '"(apikey|api_key|token|password|value)"|Bearer |X-Webhook-Key' datasheet-troubleshooter.json
```

The only hits should be credential **names**. Save it as `n8n/workflows/datasheet-troubleshooter.json`
and commit it. On a fresh n8n, import it and re-select the credentials in each node.

### 11.10 Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Empty page at `/n8n/` | nginx doesn't strip the prefix: `proxy_pass http://n8n:5678/;` (11.1) |
| `404` "webhook … is not registered" | Workflow not published (production URL), or "Listen for test event" not running (test URL), or `/n8n` in the URL from inside Docker |
| `403` "Authorization data is wrong!" | `X-Webhook-Key` doesn't match the Header Auth credential |
| `504 Gateway Time-out` on the `curl` through nginx | The agent took longer than nginx waits: `proxy_read_timeout 600s` in the `/n8n/` block (step 5), then `docker compose restart nginx` |
| MCP Client Tool: 401 / 421 | 401: wrong key in the Bearer credential. 421: endpoint host isn't `datasheet-mcp:8000` |
| Agent answers without calling a tool | The model doesn't support tool calls well: use `gemma4:26b` (11.3); keep the "Use the datasheet tools before answering" rule |
| Agent loops until Max Iterations | Small model repeats the same call. Lower the number of tools (only `get_spec` + `search_datasheet`), or use the GPU model |
| Open WebUI tool says "cannot reach n8n" | URL with `/n8n` or `https://localhost`; from the container it is `http://n8n:5678/webhook/…` |
| The answer arrives in n8n but Open WebUI times out | Raise `TIMEOUT_S`, use a faster model |

## 12. Evaluation methodology (required by CLAUDE.md)

Define success criteria **before** comparing approaches.

1. **Question set** (`eval/questions.csv`): about 40–60 questions with a ground-truth answer and
   source page. Cover these categories:
    - single spec lookup ("DS18B20 resolution options")
    - spec with conditions (min/typ/max at a given voltage)
    - cross-document comparison ("BMP180 vs BMP280 pressure accuracy")
    - calculation (altitude from pressure, °F conversion)
    - troubleshooting or wiring ("DHT22 returns NaN")
    - **out-of-scope / unanswerable** questions, to test refusal and hallucination
2. **Metrics:**
    - exact numeric correctness, including unit
    - correct source citation
    - hallucination rate on unanswerable questions
    - latency (seconds) and tokens/s
    - optionally, LLM-as-judge scoring on the GPU model, plus a manual check of a sample
3. **Configurations to compare:**
    1. raw model
    2. system prompt (Modelfile)
    3.  - RAG (default settings)
    4.  - RAG (tuned chunking, hybrid search)
    5.  - Tools/MCP
    6. n8n agent
    7. optional LoRA model

    Run each on local CPU and on the GPU model.

4. Automate the runs with a script that calls the Open WebUI API
   (`/api/chat/completions` with a user API key). This makes the runs reproducible. Save results
   to `eval/results_<config>.csv`.

## 13. Optional: LoRA / QLoRA fine-tuning (Lab 4 Medium article)

The VM has no GPU, so **do not train on it**.

1. Generate a Q/A dataset from the datasheets, from your eval questions (keep a held-out split),
   and with a GPU LLM.
2. Run QLoRA (HF `peft` + `trl`, or Unsloth) on Colab or the school GPU with `llama3.2:3b` as
   the base model.
3. Export a GGUF adapter or a merged GGUF. Import it with a Modelfile (`FROM llama3.2:3b` +
   `ADAPTER ./adapter.gguf`) and run `ollama create`.
4. Compare it with RAG in step 12. Expect fine-tuning to improve style and format but not exact
   numeric recall. Discuss this in the report.

## 14. Operations, security, and deliverables

- **Persistence:** all state lives in Docker volumes. Back up before risky changes:
    ```bash
    docker run --rm -v open-webui:/v -v $PWD:/b alpine tar czf /b/owui-backup.tgz -C /v .
    ```
- **Logs:** `docker compose logs -f <service>`. Use `OLLAMA_DEBUG=1` to see context size and
  token counts (Lab 2).
- **Security:**
    - Signup disabled.
    - Ollama and MCP are not published.
    - Use separate keys: Open WebUI key ≠ MCP key ≠ LLM_API_KEY.
    - Keep `.env` out of Git (`echo .env >> .gitignore`).
    - Restrict MCP and tool access to the owner or group.
    - Never put passwords in reports. Your Lab 1 report contains an SSH password: change that
      password.
- **Resource sharing:** stay within 8 GB RAM and 4 vCPU unless the teacher approves more.
- **Final checklist:**
    - [ ] VM named `chatbot-NAME1-NAME2`; unused VMs deleted
    - [ ] `https://k2vm-XXX.mde.epf.fr` serves Open WebUI; `/n8n/` serves n8n
    - [ ] Datasheet Assistant model (prompt + RAG + tools/MCP) works with citations
    - [ ] n8n troubleshooting agent callable from Open WebUI
    - [ ] Evaluation results table comparing all configurations (CPU vs GPU)
    - [ ] Report: problem statement, success criteria, architecture diagram, settings, results,
          limits (hallucinations, tables in PDFs, latency), cost and energy discussion (Lab 1)
    - [ ] Repo with compose, nginx, Modelfile, MCP server, tools, workflows and eval scripts;
          no secrets
