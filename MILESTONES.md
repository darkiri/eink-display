# Project Milestones & Status

Track progress here as each milestone is completed. Update statuses and "Next Steps" at the end of every milestone.

---

## Summary Table

| Milestone | Title | Status | Notes |
| :--- | :--- | :--- | :--- |
| **Pre-0** | Requirements, Research & Design Decisions | **Done** | UI/UX, S-Bahn APIs & architecture analyzed; all decisions locked |
| **0** | Project Documentation & Repository Setup | **Done** | `README.md`, `DESIGN.md`, `MILESTONES.md`, `AGENTS.md`, `.gitignore`, `.env.example` |
| **1** | Server Scaffold, Config & Schedule Engine | **Done** | `config.py`, `models.py`, `schedule.py`; 55 `pytest` tests passing |
| **2** | Home Assistant & DB OpenBoards v1 Clients | Pending | Needs user HA entity IDs/token + DB API key for live fixture verification |
| **3** | 3-Color German E-Ink Renderer & Visual Previews | **Next** | Can start immediately with fixture data (no API keys needed) |
| **4** | FastAPI Server, Pollers, Telemetry & Docker | Pending | Combines Milestones 1–3 + security hardening + `docker-compose.yml` |
| **5** | PlatformIO ESP32-S3 Firmware & Hardware Verification | Pending | Flash XIAO EE04, verify jumpers, display, `KEY0`, ADC & deep sleep |

---

## Completed So Far

### Pre-0: Requirements Gathering, Research & Design Lock-In *(Done)*
- [x] Clarified requirements: German UI, living-room ambient temp + 3 warmer radiator thermostats (temp + humidity, using HA device names), Neugilching S-Bahn S8 eastbound (2–3 trains, delays/cancellations/disruptions), Home Assistant DWD forecast (`Heute`/`Morgen` + `dwd_weather_warnings`), 2000 mAh LiPo battery, Docker deployment on Raspberry Pi.
- [x] Completed 3 parallel research tracks:
  - **UI/UX:** Recommended Landscape `800 × 480` Concept A, strict 3-color red-ink budget, DIN 5008 German formatting, 3.5:1 separation of room vs. radiator temps, and edge-case degradation rules.
  - **S-Bahn Data Sources:** Identified **DB OpenBoards API v1** (replacing deprecated Timetables v1) and verified Neugilching EVA `8004249` (`MNGH`), eastbound filtering gotchas, and why legacy HAFAS / geOps were rejected.
  - **System Architecture:** Verified EE04 pinout, `GxEPD2_750c_Z08` driver, `GPIO43`/`GPIO6` deep-sleep hygiene, HA 2024.3+ `weather.get_forecasts?return_response=true`, and 2000 mAh LiPo runtime (~4–6 months).
- [x] Locked final user decisions:
  - Landscape `800 × 480` Concept A
  - DB OpenBoards API v1 as sole S-Bahn source (no fallback)
  - Refresh schedule: 5 min Mon–Fri `06:00–08:30`, 30 min daytime, deep sleep `23:00–06:00` (`Europe/Berlin`)
  - Backend: Python 3.12 + FastAPI + Pillow in Docker
  - Firmware: PlatformIO C++ (`GxEPD2`) thin client
  - `dwd_weather_warnings` enabled; radiator labels pulled from HA device names

### Milestone 0: Project Documentation & Repository Setup *(Done)*
- [x] Created [README.md](README.md) with overview, stack, ASCII diagrams, and prerequisites checklist.
- [x] Created [DESIGN.md](DESIGN.md) as the complete single source of truth for hardware, architecture, schedule, APIs, UI/UX, and security.
- [x] Created [MILESTONES.md](MILESTONES.md) (this file) tracking progress, completed work, and next steps.
- [x] Created [AGENTS.md](AGENTS.md) with session conventions, non-negotiable invariants, and verification commands.
- [x] Created [.gitignore](.gitignore) and [.env.example](.env.example) (placeholders only, no real secrets).

---

## Upcoming Milestones

### Milestone 1: Server Scaffold, Config & Schedule Engine *(Done)*
- [x] Checked dependency safety scanner (`scan_dependencies` skill — SecureCoder extension not active in this environment; skipped per skill rules).
- [x] Created [server/pyproject.toml](server/pyproject.toml) and package layout under `server/app/` and `server/tests/`.
- [x] Implemented [server/app/config.py](server/app/config.py) (Pydantic Settings, fail-closed required secrets, missing/empty secret rejection, HTTPS enforcement on `DB_OPENBOARDS_URL`, `127.0.0.1` default host, regex allow-lists for HA entity & webhook IDs).
- [x] Implemented [server/app/models.py](server/app/models.py) (`ClimateData`, `RadiatorReading`, `Departure`, `WeatherDay`, `WeatherWarning`, `DeviceTelemetry`, `DashboardState`, `sanitize_text`, `estimate_lipo_pct`, semantic fingerprint).
- [x] Implemented [server/app/schedule.py](server/app/schedule.py) (`Europe/Berlin` DST-safe sleep calculator, `180 s` min guardrail, `is_sbahn_polling_active`).
- [x] Added [server/tests/test_schedule.py](server/tests/test_schedule.py) and [server/tests/test_config_and_models.py](server/tests/test_config_and_models.py) covering weekday commute, weekends, boundary clamping (`05:59`, `08:25`, `08:30`, `22:55`, `23:00`), CET/CEST DST transitions, fail-closed config, and domain model rules.
- [x] Verified `pytest` passes (`55 passed`).

### Milestone 2: Home Assistant & DB OpenBoards v1 Clients
- [ ] Implement `server/app/clients/home_assistant.py`:
  - `POST /api/template` for room temp + 3 radiator temp/humidity pairs + HA device names.
  - `POST /api/services/weather/get_forecasts?return_response=true` (`daily` + `hourly`).
  - `GET /api/states/<HA_DWD_WARNINGS_ENTITY>` for Level 0–4 warnings.
- [ ] Implement `server/app/clients/db_openboards.py`:
  - `POST .../open-boards/v1/departures` for EVA `8004249` with verified HTTPS.
  - Eastbound S8 filter (no destination whitelist, no `Gleis 2`-only rule), cancellation/early-termination/platform-change detection, message deduplication.
- [ ] Run live diagnostic script against user's HA & DB OpenBoards API key, save anonymized JSON fixtures in `server/tests/fixtures/`, and confirm exact nested field paths.
- [ ] Add `test_home_assistant.py` and `test_db_openboards.py` covering all parsing edge cases.

### Milestone 3: 3-Color German E-Ink Renderer & Visual Previews *(Next)*
- [ ] Bundle open-source fonts (`Roboto` or `IBM Plex Sans`, Regular/Medium/Bold, German glyphs) in `server/assets/fonts/`.
- [ ] Bundle/generate crisp bold-stroke 1-bit icons (weather, radiator, droplet, wind, sun, battery, warning) in `server/assets/icons/`.
- [ ] Implement `server/app/renderer/canvas.py` (dual 1-bit `'1'` planes, `fontmode="1"`, red-over-black masking, `96,000 B` packing, RGB preview export).
- [ ] Implement `server/app/renderer/text_utils.py` (pixel-exact wrapping, S-Bahn boilerplate stripping, German abbreviations, DIN 5008 formatters).
- [ ] Implement `server/app/renderer/layout.py` (Concept A `800 × 480` layout + all dynamic edge states).
- [ ] Add `test_renderer.py` generating visual PNGs for 6 scenarios: normal, delays + cancellation, long disruption, DWD Unwetter, night `Betriebsruhe`, and stale/low-battery. Inspect all 6 visually.

### Milestone 4: FastAPI Server, Background Pollers, Telemetry & Docker Packaging
- [ ] Implement `server/app/cache.py` (semantic SHA-256 `ETag`, `Stand: HH:MM` update policy, RAM-cached `96,000 B` frame + `preview.png`).
- [ ] Implement `server/app/telemetry.py` (optional forwarding of ESP32 battery/RSSI/wake-reason headers to HA webhook).
- [ ] Implement `server/app/main.py` (lifespan async pollers, `GET /api/v1/frame`, `GET /preview.png`, `GET /api/v1/debug/state`, `GET /health`).
- [ ] Security hardening: constant-time `X-API-Key` auth (`hmac.compare_digest`), per-IP rate limiting, strict security headers, GET allow-list, Pydantic header bounds/regex, log scrubbing.
- [ ] Create non-root, read-only `server/Dockerfile` and root `docker-compose.yml` (with `extra_hosts` for HA host networking if needed).
- [ ] Add `test_api.py` (auth, rate limit, `200` vs `304`, security headers, malformed header rejection, stale S-Bahn guardrail) and verify `pytest` passes.

### Milestone 5: PlatformIO ESP32-S3 Firmware & Hardware Bench Verification
- [ ] Create `firmware/platformio.ini` (`seeed_xiao_esp32s3`, pinned `GxEPD2`).
- [ ] Create `firmware/include/pins.h` (verified EE04 map) and `firmware/include/config.h.example`.
- [ ] Implement `firmware/src/main.cpp` (~300 lines: ADC sample w/ `GPIO6`, `< 3.35 V` cutoff, static IP + RTC BSSID fast-connect, `If-None-Match`/`304`, Wi-Fi OFF before refresh, `GxEPD2_750c_Z08` write + light-sleep on `BUSY`, `hibernate()` + `GPIO43`/`GPIO6` LOW + SPI isolation, `KEY0` `EXT0` wake, exponential backoff).
- [ ] Build-verify with `pio run`.
- [ ] Bench test: verify EE04 jumpers (`24-pin FPC`, `0.47 Ω` RESE), flash board, inspect live 3-color paint, test `KEY0` button wake, calibrate battery ADC against multimeter, verify deep-sleep hygiene.
- [ ] Deploy `docker-compose.yml` on Raspberry Pi and verify end-to-end wake/sleep cycles.

---

## Next Steps & Prerequisites Needed From User

- **Can start immediately (no credentials required):** **Milestone 3** (3-color German renderer & visual previews with synthetic fixtures).
- **Needed before live verification in Milestone 2:**
  - `DB_CLIENT_ID` and `DB_API_KEY` from DB API Marketplace (`OpenBoards` subscription)
  - `HA_BASE_URL`, `HA_TOKEN`, and entity IDs (`HA_ROOM_TEMP_ENTITY`, 3× radiator temp/humidity pairs, `HA_DWD_WEATHER_ENTITY`, `HA_DWD_WARNINGS_ENTITY`)
- **Needed before Milestone 5 flashing:**
  - Wi-Fi SSID/password, optional static IP settings, and Raspberry Pi LAN IP/port.
