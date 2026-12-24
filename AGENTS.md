# Agent Guidelines (`AGENTS.md`)

Instructions and non-negotiable invariants for AI coding agents working in this repository.

## Session Start & Wrap-Up

1. **Always read [DESIGN.md](DESIGN.md) and [MILESTONES.md](MILESTONES.md)** before writing code so decisions stay consistent.
2. **Update [MILESTONES.md](MILESTONES.md)** whenever you complete tasks, finish a milestone, or discover follow-up work.
3. Keep changes scoped to the active milestone — do not speculatively build future milestones or add unrequested features (e.g., no fallback S-Bahn APIs).

## Tech Stack & Layout

- **`server/`** — Python 3.12, FastAPI, Uvicorn, `httpx`, `pydantic-settings`, Pillow, `pytest`. Containerized via non-root `Dockerfile` and `docker-compose.yml`.
- **`firmware/`** — PlatformIO C++ (Arduino framework) for `seeed_xiao_esp32s3` using `GxEPD2`.
- Keep backend and firmware strictly decoupled via the HTTP wire contract documented in `DESIGN.md` §4.3.

## Non-Negotiable Invariants

### Display & German UI/UX
- **Orientation & Layout:** Landscape `800 × 480`, Concept A asymmetric 2-column grid (`12 px` outer safe margin).
- **1-Bit Dual-Plane Rendering:** Render onto two native 1-bit Pillow canvases (`"1"`) with `fontmode="1"`. Never use grayscale anti-aliasing or dithering on text/UI. `red` masks out `black` so no pixel is active on both planes.
- **Red-Ink Budget (`≤ 5%`):** Never color warm radiator temperatures Red. Reserve Red strictly for actionable alerts (`≥ +3 Min` S-Bahn delay, `Fällt aus`, shortened terminus, unexpected platform change, `STÖRUNG` bar, DWD warnings, humidity `< 35 %` or `> 65 %`, low battery `< 20 %`, stale/offline).
- **Typography & Locale:** Hard minimum `14 px`. All UI copy is **German** using DIN 5008 formatting (`21,4 °C`, `3,4 mm`, `4,5 Std.`, `Stand: 14:15`, 24h time).
- **Visual Separation:** Preserve the 3.5:1 scale ratio between main room temp (`66 px` Bold) and radiator temps (`18 px` under `1 px` dotted `HEIZKÖRPER` divider).

### Data Sources & Schedule
- **DB OpenBoards API v1 ONLY (no fallback):** EVA `8004249` (`MNGH`, Neugilching). Do **not** add MVV/MVG/HAFAS/geOps fallbacks unless explicitly requested.
- **Eastbound S8 Filter Gotchas:** Never filter by a hardcoded destination whitelist (`Flughafen`/`Ostbahnhof`) or strictly by `Gleis 2`. Match via-stops (`Gilching-Argelsried`, `Germering-Unterpfaffenhofen`, `Pasing`) or exclude westbound (`Weßling`, `Steinebach`, `Seefeld-Hechendorf`, `Herrsching`). Highlight early terminations and platform changes.
- **Stale S-Bahn Guardrail:** If cached S-Bahn data is **`> 15 min` old**, never display old departure times as live — show Red `S-Bahn-Daten veraltet (HH:MM)`.
- **Home Assistant (Modern 2024.3+):** Use `POST /api/services/weather/get_forecasts?return_response=true` (never deprecated `.attributes.forecast`). Pull human-readable radiator names from the HA Device Registry via `POST /api/template` (`device_attr(..., 'name_by_user') or device_attr(..., 'name')`).
- **Refresh Schedule (`Europe/Berlin`, DST-safe):** Mon–Fri `06:00–08:30` every `5 min`; daytime (Mon–Fri `08:30–23:00`, Sat–Sun `06:00–23:00`) every `30 min`; night `23:00–06:00` deep sleep targeting `06:00:05`. Minimum sleep interval: `180 s`.
- **Semantic `ETag`:** Compute `ETag` over normalized meaningful state (not the ticking clock) so `304 Not Modified` skips actually fire. Update `Stand: HH:MM` only on redraw or after `≥ 60 min`.

### Hardware & Firmware (XIAO EE04 + Waveshare 7.5" B)
- **Driver:** `GxEPD2_3C<GxEPD2_750c_Z08, GxEPD2_750c_Z08::HEIGHT>` (`800 × 480`). **Never** use `Z90`. Use `2 ms` reset pulse.
- **Pinout:** `SCK=7, MOSI=9, CS=44, DC=10, RST=38, BUSY=4, PWR=43, ADC=1, ADC_EN=6, KEY0=2, KEY1=3, KEY2=5`.
- **Serial:** Use **native USB CDC** (`GPIO43`/`GPIO44` overlap UART0).
- **Power Hygiene:** Pull `GPIO43 (PWR)` and `GPIO6 (ADC_EN)` **LOW**, call `display.hibernate()`, and isolate SPI pins before `esp_deep_sleep_start()`. Turn **Wi-Fi OFF** before the ~16–20 s EPD refresh and use ESP32-S3 light-sleep waiting on `BUSY` (`GPIO4`).

### Security Rules
- **No hardcoded secrets or literal fallbacks.** `EINK_API_KEY` is always required on startup (fail-closed); `HA_TOKEN` and `DB_CLIENT_ID` + `DB_API_KEY` are loaded strictly from environment variables / `.env` and required fail-closed whenever their respective backend integration is configured. Never log secrets.
- **Never commit** `.env`, `.env.local`, or `firmware/include/config.h`.
- **Scan dependencies** before importing or adding any new package (use the environment's dependency scanner when available).
- Require `X-API-Key` (`hmac.compare_digest`) + per-IP rate limiting on all data endpoints (`/api/v1/frame`, `/preview.png`, `/api/v1/debug/state`). `/health` returns only `{"status": "ok"}`.
- Apply security headers, GET allow-list, Pydantic validation on telemetry headers, and sanitize untrusted upstream text before rendering/logging.
- Enforce verified HTTPS (TLS 1.2+) for outbound DB OpenBoards requests.
- Local dev/test servers must bind to `127.0.0.1` (never `0.0.0.0` outside Docker).
- Keep the `TODO(security)` note regarding plain HTTP on private LAN unless TLS reverse proxying is implemented.

## Verification Commands

- **Server unit & API tests:** `cd server && pytest`
- **Visual renderer previews (Milestone 3+):** Run `test_renderer.py` and visually inspect every generated PNG in `server/out/` (strict 3-color palette `#FFFFFF`/`#000000`/`#D02020`, crisp 1-bit text, zero clipping, German formatting).
- **Firmware build (Milestone 6):** `cd firmware && pio run`
