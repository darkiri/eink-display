# Project Milestones & Status

Track progress here as each milestone is completed. Update statuses and "Next Steps" at the end of every milestone.

---

## Summary Table

| Milestone | Title | Status | Notes |
| :--- | :--- | :--- | :--- |
| **Pre-0** | Requirements, Research & Design Decisions | **Done** | UI/UX, S-Bahn APIs & architecture analyzed; all decisions locked |
| **0** | Project Documentation & Repository Setup | **Done** | `README.md`, `DESIGN.md`, `MILESTONES.md`, `AGENTS.md`, `.gitignore`, `.env.example` |
| **1** | Server Scaffold, Config & Schedule Engine | **Done** | `config.py`, `models.py`, `schedule.py`; 59 `pytest` tests passing |
| **2** | ESP32 ↔ Pi Web Server API & Standalone Server | **Next** | Frozen wire contract + Dockerized server serving no-data image (no backend creds needed) |
| **3** | 3-Color German E-Ink Renderer & Visual Previews | Pending | Full Concept A layout + visual previews (no backend creds needed) |
| **4** | Home Assistant Data Integration | Pending | Climate, HA device names, DWD weather/warnings & telemetry (independent of DB) |
| **5** | DB OpenBoards v1 S-Bahn Data Integration | Pending | Neugilching S8 real-time departures & disruptions (independent of HA) |
| **6** | PlatformIO ESP32-S3 Firmware & Bench Verification | Pending | Depends only on Milestone 2 API; flash & test XIAO EE04 end-to-end |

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

### Milestone 2: ESP32 ↔ Pi Web Server API & Standalone No-Data Server *(Next)*
- [ ] Formally freeze the ESP32 ↔ Pi HTTP wire contract in `DESIGN.md` §4.3:
  - Exact bit/byte packing order of the `96,000 B` dual-plane payload (`48,000 B` Black MSB-first, `0=black`/`1=white` verified against `GxEPD2_750c_Z08::writeImage` + `48,000 B` Red).
  - Endpoints: `GET /api/v1/frame`, `GET /preview.png`, `GET /api/v1/debug/state`, `GET /health`.
  - Request headers: `X-API-Key`, `If-None-Match`, `X-Battery-V`, `X-RSSI`, `X-Wake-Reason`.
  - Response headers: `ETag`, `X-Sleep-Seconds`.
  - Status codes: `200`, `304`, `401`, `422`, `429`.
- [ ] Update `server/app/config.py` so `EINK_API_KEY` remains strictly required on startup, while Home Assistant (`HA_*`) and DB OpenBoards (`DB_*`) settings become **independently optional** backend groups (omitted group disables that backend cleanly; partially provided group or empty secrets fail closed on startup).
- [ ] Implement `server/app/renderer/canvas.py` (dual 1-bit `800 × 480` Black + Red canvases, `96,000 B` binary frame export, RGB `#FFFFFF`/`#000000`/`#D02020` PNG preview export) and a clean initial German no-data placeholder renderer (`Stand: HH:MM`, battery status if reported, and `"Keine Daten konfiguriert"` panels).
- [ ] Implement `server/app/cache.py` (semantic SHA-256 `ETag`, `Stand: HH:MM` update policy, in-RAM `96,000 B` frame & `preview.png` cache).
- [ ] Implement `server/app/main.py` (FastAPI endpoints, constant-time `X-API-Key` auth via `hmac.compare_digest`, per-IP rate limiting, strict security headers, GET allow-list, Pydantic telemetry header validation, log scrubbing).
- [ ] Create non-root, read-only `server/Dockerfile` and root `docker-compose.yml` (with `extra_hosts` for HA host networking when enabled) so the server can run on the Raspberry Pi immediately without HA or DB credentials.
- [ ] Add `server/tests/test_api.py` (standalone boot with only `EINK_API_KEY`, auth, rate limit, `200` `96,000 B` vs `304`, security headers, malformed header rejection, partial-backend fail-closed config tests) and verify `pytest` passes.

### Milestone 3: 3-Color German E-Ink Dashboard Renderer & Visual Previews
- [ ] Bundle open-source fonts (`Roboto` or `IBM Plex Sans`, Regular/Medium/Bold, German glyphs) in `server/assets/fonts/`.
- [ ] Bundle/generate crisp bold-stroke 1-bit icons (weather, radiator, droplet, wind, sun, battery, warning) in `server/assets/icons/`.
- [ ] Implement `server/app/renderer/text_utils.py` (pixel-exact wrapping, S-Bahn boilerplate stripping, German abbreviations, DIN 5008 formatters).
- [ ] Implement full Concept A `server/app/renderer/layout.py` (`800 × 480` layout + all dynamic edge states, including graceful per-panel `"Keine Daten"` rendering when only one or neither backend is configured).
- [ ] Add `server/tests/test_renderer.py` generating visual PNGs across 7 scenarios: no-data standalone, normal, delays + cancellation, long disruption, DWD Unwetter, night `Betriebsruhe`, and stale/low-battery. Inspect all 7 visually.

### Milestone 4: Home Assistant Data Integration *(Climate, DWD Weather & Telemetry)*
- [ ] Implement `server/app/clients/home_assistant.py`:
  - `POST /api/template` for room temp + 3 radiator temp/humidity pairs + HA Device Registry names.
  - `POST /api/services/weather/get_forecasts?return_response=true` (`daily` + `hourly`).
  - `GET /api/states/<HA_DWD_WARNINGS_ENTITY>` for Level 0–4 warnings.
- [ ] Implement `server/app/telemetry.py` (optional forwarding of ESP32 battery/RSSI/wake-reason headers to HA webhook).
- [ ] Wire background HA pollers into `main.py` (`2 min` sensors/warnings, `15 min` DWD forecasts) enabled automatically when `HA_*` settings are configured.
- [ ] Capture anonymized live HA fixtures in `server/tests/fixtures/` and add `server/tests/test_home_assistant.py`.

### Milestone 5: DB OpenBoards v1 S-Bahn Data Integration
- [ ] Implement `server/app/clients/db_openboards.py`:
  - `POST .../open-boards/v1/departures` for EVA `8004249` with verified HTTPS.
  - Eastbound S8 filter (no destination whitelist, no `Gleis 2`-only rule), cancellation/early-termination/platform-change detection, message deduplication.
- [ ] Wire background S-Bahn poller into `main.py` (`1 min` during `05:55–23:00`, paused overnight) enabled automatically when `DB_*` settings are configured, enforcing the `> 15 min` Red `S-Bahn-Daten veraltet (HH:MM)` guardrail.
- [ ] Capture anonymized live DB OpenBoards fixture in `server/tests/fixtures/` and add `server/tests/test_db_openboards.py`.

### Milestone 6: PlatformIO ESP32-S3 Firmware & Hardware Bench Verification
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
