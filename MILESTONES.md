# Project Milestones & Status

Track progress here as each milestone is completed. Update statuses and "Next Steps" at the end of every milestone.

---

## Summary Table

| Milestone | Title | Status | Notes |
| :--- | :--- | :--- | :--- |
| **Pre-0** | Requirements, Research & Design Decisions | **Done** | UI/UX, S-Bahn APIs & architecture analyzed; all decisions locked |
| **0** | Project Documentation & Repository Setup | **Done** | `README.md`, `DESIGN.md`, `MILESTONES.md`, `AGENTS.md`, `.gitignore`, `.env.example` |
| **1** | Server Scaffold, Config & Schedule Engine | **Done** | `config.py`, `models.py`, `schedule.py`; 59 `pytest` tests passing |
| **2** | ESP32 ↔ Pi Web Server API & Standalone Server | **Done** | Frozen 96 KB wire contract, standalone FastAPI + Docker server; 73 `pytest` tests passing |
| **3** | 3-Color German E-Ink Renderer & Visual Previews | **Done** | IBM Plex Sans, 24 1-bit icons, Concept A layout, 7 verified PNG scenarios (`85 passed`) |
| **4** | Home Assistant Data Integration | **Done** | Climate, `friendly_name`, DWD daily/hourly & warnings, telemetry webhook, pollers |
| **5** | DB OpenBoards v1 S-Bahn Data Integration | **Done** *(spec)* | Client, eastbound S8 filter, poller & tests done; live fixture pending DB portal |
| **6** | PlatformIO ESP32-S3 Firmware & Bench Verification | **Next** | Depends only on Milestone 2 API; flash & test XIAO EE04 end-to-end |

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

### Milestone 2: ESP32 ↔ Pi Web Server API & Standalone No-Data Server *(Done)*
- [x] Formally froze the ESP32 ↔ Pi HTTP wire contract in [DESIGN.md](DESIGN.md) §4.3 (`96,000 B` Black+Red MSB-first active-low layout, endpoints, headers, status codes, semantic `ETag`).
- [x] Updated [server/app/config.py](server/app/config.py) so `EINK_API_KEY` remains strictly required on startup, while Home Assistant (`HA_*`) and DB OpenBoards (`DB_*`) settings are independently optional all-or-nothing backend groups (fail-closed if partially configured).
- [x] Implemented [server/app/renderer/canvas.py](server/app/renderer/canvas.py) (dual 1-bit `800 × 480` Black + Red planes with byte-level red-over-black masking, `96,000 B` export, strict 3-color RGB PNG preview) and standalone German no-data placeholder layout in [server/app/renderer/layout.py](server/app/renderer/layout.py).
- [x] Implemented [server/app/cache.py](server/app/cache.py) (semantic SHA-256 `ETag`, 60-min `Stand: HH:MM` policy, RAM cache).
- [x] Implemented [server/app/main.py](server/app/main.py) (constant-time `X-API-Key` auth, bounded per-IP rate limiting, GET-only allow-list, security headers, Pydantic telemetry header validation).
- [x] Created hardened non-root, read-only [server/Dockerfile](server/Dockerfile), [docker-compose.yml](docker-compose.yml), and root/`.dockerignore` + `.gitignore` secret guards.
- [x] Added [server/tests/test_api.py](server/tests/test_api.py) and expanded [server/tests/test_config_and_models.py](server/tests/test_config_and_models.py); verified `pytest` passes (`73 passed`).

### Milestone 3: 3-Color German E-Ink Dashboard Renderer & Visual Previews *(Done)*
- [x] Bundled open-source **IBM Plex Sans** (`Regular`, `Medium`, `Bold` + `OFL.txt`) in `server/assets/fonts/` and wired `load_font(size, weight)` in [canvas.py](server/app/renderer/canvas.py).
- [x] Generated 24 crisp bold-stroke 1-bit PNG icons (weather incl. Red lightning accents, radiator, droplet, wind, sun, warning, moon, wifi-off) in `server/assets/icons/` via [icons.py](server/app/renderer/icons.py), and added `COPY assets ./assets` to [server/Dockerfile](server/Dockerfile).
- [x] Implemented [server/app/renderer/text_utils.py](server/app/renderer/text_utils.py) (DIN 5008 formatters, S-Bahn boilerplate stripping, German abbreviations, destination normalization, pixel-exact truncation & wrapping).
- [x] Implemented full Concept A [server/app/renderer/layout.py](server/app/renderer/layout.py) (`800 × 480` layout + all dynamic edge states including per-panel `"Keine Daten"`, DWD Warning Levels 1–4, long disruption 3rd-train auto-drop, `Betriebsruhe`, stale S-Bahn guardrail, `OFFLINE`, and low battery).
- [x] Added [server/tests/test_renderer.py](server/tests/test_renderer.py) generating and visually inspecting all 7 scenario PNGs in `server/out/`; verified `pytest` passes (`85 passed`).

### Milestone 4: Home Assistant Data Integration *(Climate, DWD Weather & Telemetry — Done)*
- [x] Updated [server/app/config.py](server/app/config.py) so `HA_ROOM_TEMP_ENTITY` and `HA_DWD_ADVANCE_WARNINGS_ENTITY` are optional within the HA backend group (displaying the radiator average and returning `null` in JSON when room sensor is not yet connected).
- [x] Implemented [server/app/clients/home_assistant.py](server/app/clients/home_assistant.py):
  - `GET /api/states/<entity_id>` for optional room temp + 3 radiator temp/humidity pairs using `friendly_name` labels.
  - `POST /api/services/weather/get_forecasts?return_response=true` (`daily` + `hourly`), converting DWD `sun_duration` seconds → hours and enriching gusts/precipitation probability.
  - `GET /api/states/<HA_DWD_WARNINGS_ENTITY>` (plus optional `HA_DWD_ADVANCE_WARNINGS_ENTITY` fallback) selecting highest severity across `1..warning_count`.
- [x] Implemented [server/app/telemetry.py](server/app/telemetry.py) for non-blocking forwarding of ESP32 battery/RSSI/wake-reason telemetry to an optional HA webhook.
- [x] Wired async HA background pollers (`2 min` sensors/warnings, `15 min` DWD forecasts) into FastAPI lifespan in [server/app/main.py](server/app/main.py).
- [x] Added anonymized fixtures in [server/tests/fixtures/ha_dwd_sample.json](server/tests/fixtures/ha_dwd_sample.json) and unit tests in [server/tests/test_home_assistant.py](server/tests/test_home_assistant.py).

### Milestone 5: DB OpenBoards v1 S-Bahn Data Integration *(Implemented against spec; live fixture pending DB portal)*
- [x] Implemented [server/app/clients/db_openboards.py](server/app/clients/db_openboards.py):
  - `POST .../open-boards/v1/departures` for EVA `8004249` with verified HTTPS (TLS 1.2+).
  - Eastbound S8 filter (no destination whitelist, no `Gleis 2`-only rule), cancellation/early-termination/platform-change detection, `Betriebsruhe` + next morning train detection, and German message deduplication.
- [x] Wired background S-Bahn poller into [server/app/main.py](server/app/main.py) (`1 min` during `05:55–23:00`, paused overnight) enabled automatically when `DB_*` settings are configured, preserving the `> 15 min` Red `S-Bahn-Daten veraltet (HH:MM)` guardrail on outage.
- [x] Added spec-compliant fixture [server/tests/fixtures/db_openboards_sample.json](server/tests/fixtures/db_openboards_sample.json) and unit tests in [server/tests/test_db_openboards.py](server/tests/test_db_openboards.py).
- [ ] Capture one real anonymized DB OpenBoards response once `developers.deutschebahn.com` exits maintenance to verify live nested field paths.

### Milestone 6: PlatformIO ESP32-S3 Firmware & Hardware Bench Verification *(Next)*
- [ ] Create `firmware/platformio.ini` (`seeed_xiao_esp32s3`, pinned `GxEPD2`).
- [ ] Create `firmware/include/pins.h` (verified EE04 map) and `firmware/include/config.h.example`.
- [ ] Implement `firmware/src/main.cpp` (~300 lines: ADC sample w/ `GPIO6`, `< 3.35 V` cutoff, static IP + RTC BSSID fast-connect, `If-None-Match`/`304`, Wi-Fi OFF before refresh, `GxEPD2_750c_Z08` write + light-sleep on `BUSY`, `hibernate()` + `GPIO43`/`GPIO6` LOW + SPI isolation, `KEY0` `EXT0` wake, exponential backoff).
- [ ] Build-verify with `pio run`.
- [ ] Bench test: verify EE04 jumpers (`24-pin FPC`, `0.47 Ω` RESE), flash board, test against the standalone Milestone 2 Pi server (or full server), inspect live 3-color paint, test `KEY0` button wake, calibrate battery ADC against multimeter, verify deep-sleep hygiene.
- [ ] Deploy `docker-compose.yml` on Raspberry Pi and verify end-to-end wake/sleep cycles.

---

## Next Steps & Prerequisites Needed From User

- **Can start immediately (no external credentials required):**
  - **Milestone 2** (frozen ESP32 ↔ Pi API & standalone Docker server serving a no-data image with only `EINK_API_KEY`)
  - **Milestone 3** (full 3-color German dashboard renderer & visual previews with synthetic fixtures)
  - **Milestone 6** (ESP32-S3 firmware depends only on Milestone 2's API and can be tested before Milestones 4–5)
- **Needed before Milestone 4 (Home Assistant integration):**
  - `HA_BASE_URL`, `HA_TOKEN`, and entity IDs (`HA_ROOM_TEMP_ENTITY`, 3× radiator temp/humidity pairs, `HA_DWD_WEATHER_ENTITY`, `HA_DWD_WARNINGS_ENTITY`)
- **Needed before Milestone 5 (DB OpenBoards integration):**
  - `DB_CLIENT_ID` and `DB_API_KEY` from DB API Marketplace (`OpenBoards` subscription)
- **Needed before Milestone 6 flashing:**
  - Wi-Fi SSID/password, optional static IP settings, and Raspberry Pi LAN IP/port.
