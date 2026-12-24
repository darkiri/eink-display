# Design Specification

This document is the single source of truth for the **7.5" 3-Color E-Ink Living Room Dashboard**. All implementation milestones follow the decisions recorded here.

---

## 1. Hardware Specification

### 1.1 Display — Waveshare 7.5" e-Paper (B) V2/V3
- **Resolution:** `800 × 480` px (active area `163.20 × 97.92 mm`, ~`125 PPI`, `0.204 mm` dot pitch).
- **Color Model:** 3-color (`Black`, `White`, `Red`), **1-bit per color plane** (no native grayscale).
  - Plane 1 (Black/White): `800 × 480 / 8 = 48,000 bytes`
  - Plane 2 (Red): `800 × 480 / 8 = 48,000 bytes`
  - Total raw frame size: **`96,000 bytes` (`93.75 KB`)**
- **Refresh Characteristics:** ~`16–20 s` typical full refresh (up to ~26 s depending on revision/temperature). **No partial refresh** on 3-color (B) panels. Waveshare recommends `≥ 180 s` minimum interval between refreshes and entering EPD hibernate/deep sleep immediately afterward.
- **Power:** ~`48 mW` (~`14.5 mA` @ `3.3 V`) typical refresh power; `< 0.01 µA` bi-stable standby.
- **GxEPD2 Driver:** `GxEPD2_3C<GxEPD2_750c_Z08, GxEPD2_750c_Z08::HEIGHT>` (maps to Good Display `GDEW075Z08`/`GDEY075Z08`, `800 × 480`).
  - **Do NOT** use `GxEPD2_750c_Z90` (that is the `880 × 528` SSD1677 HD panel).
  - Use a `2 ms` reset pulse: `display.init(115200, true, 2, false)`.

### 1.2 Controller Board — Seeed Studio XIAO ePaper Display Board EE04
- **MCU:** XIAO ESP32-S3 Plus (**8 MB OPI PSRAM**, **16 MB SPI Flash**, Wi-Fi/BLE).
- **Verified GPIO Pinout:**

| Function | GPIO | Notes |
| :--- | :--- | :--- |
| `EPD_SCK` | `GPIO7` | SPI Clock |
| `EPD_MOSI` | `GPIO9` | SPI MOSI |
| `EPD_CS` | `GPIO44` | SPI Chip Select (overlaps UART0 RX) |
| `EPD_DC` | `GPIO10` | Data / Command |
| `EPD_RST` | `GPIO38` | Hardware Reset |
| `EPD_BUSY` | `GPIO4` | Busy indicator (used for light-sleep wakeup during refresh) |
| `EPD_PWR` | `GPIO43` | EPD power-rail load switch (overlaps UART0 TX) |
| `BAT_ADC` | `GPIO1` (`A0`) | Battery voltage via 2:1 divider |
| `ADC_EN` | `GPIO6` (`D5`) | Gates the battery divider; pull HIGH ~10 ms to read, then **LOW before sleep** |
| `KEY0` | `GPIO2` | RTC-capable user button — configured as `EXT0` on-demand wakeup |
| `KEY1` | `GPIO3` | RTC-capable user button (reserved) |
| `KEY2` | `GPIO5` | RTC-capable user button (reserved) |

- **Serial Logging:** Because `GPIO43`/`GPIO44` overlap hardware UART0, always use **native USB CDC** for serial debug output.
- **Hardware Jumper Check:** EE04 supports 24-pin and 50-pin FPC panels. Waveshare 7.5" (B) requires the **24-pin FPC** setting and **`0.47 Ω` RESE** current-sense jumper.
- **Deep-Sleep Hygiene:** Pull both `GPIO43 (EPD_PWR)` and `GPIO6 (ADC_EN)` **LOW**, call `display.hibernate()`, and isolate SPI pins before `esp_deep_sleep_start()` to prevent divider leakage and clamp-diode back-powering. Realistic board deep-sleep draw is **`~50–100 µA`**.

---

## 2. System Architecture & Engineering Tradeoffs

### 2.1 Chosen Architecture
**Server-Side Rendering on Raspberry Pi (Python 3.12 + FastAPI + Pillow)** paired with a **PlatformIO C++ (`GxEPD2`) thin client** on the XIAO EE04.

```text
+-------------------------------------------------------------------------+
|                        Raspberry Pi (Docker Host)                       |
|                                                                         |
|  +---------------------------+      +--------------------------------+  |
|  | Home Assistant Container  |      |   eink-server Container        |  |
|  | - Main room temp          |<---->|   (Python 3.12/FastAPI/Pillow) |  |
|  | - 3x radiator temp/hum    |      |                                |  |
|  | - DWD weather.get_forecasts REST |  [Async Background Pollers]    |  |
|  | - DWD weather warnings    |      |   - HA sensors/warn (2 min)    |  |
|  | - Telemetry webhook (opt) |<-----|   - DWD forecasts (15 min)     |  |
|  +---------------------------+      |   - DB OpenBoards S8 (1 min,   |  |
|                                     |     paused 23:00–05:55) <------+--+--> DB OpenBoards v1
|                                     |         |                      |  |      (HTTPS)
|                                     |         v                      |  |
|                                     |  [Dual-Bitplane Renderer]      |  |
|                                     |   800x480 B/W + Red (96 KB)    |  |
|                                     |   + semantic SHA-256 ETag      |  |
|                                     |   + preview.png                |  |
|                                     |         |                      |  |
|                                     |         v (RAM cache <15 ms)   |  |
|                                     |  GET /api/v1/frame             |  |
|                                     |  GET /preview.png              |  |
|                                     +----------------+---------------+  |
+------------------------------------------------------|------------------+
                                                       | Local Wi-Fi (HTTP + X-API-Key)
                                                       | Req: If-None-Match, X-Battery-V,
                                                       |      X-RSSI, X-Wake-Reason
                                                       | Res: 200 (96 KB) or 304
                                                       |      ETag, X-Sleep-Seconds
                                                       v
+-------------------------------------------------------------------------+
|         Seeed XIAO ePaper EE04 (ESP32-S3 Plus) + 2000 mAh LiPo          |
|  1. Wake (RTC timer or KEY0/GPIO2) -> Sample Battery (GPIO6 + GPIO1)    |
|  2. If V < 3.35 V: draw low-battery warning once & sleep 24 h           |
|  3. Fast-Connect Wi-Fi (Static IP + RTC BSSID/ch) -> GET /api/v1/frame  |
|  4. Read headers + payload -> Turn Wi-Fi OFF immediately                |
|  5. If 200: PWR(GPIO43)=HIGH -> GxEPD2 writeImage -> Light-Sleep BUSY   |
|             -> display.hibernate() -> PWR(GPIO43)=LOW + isolate SPI     |
|  6. If 304: Skip EPD refresh entirely                                   |
|  7. Deep Sleep for X-Sleep-Seconds (or backoff 5 -> 15 -> 30 min)       |
+-------------------------------------------------------------------------+
```

### 2.2 Architecture & Stack Tradeoffs Considered

| Option | Verdict | Rationale |
| :--- | :--- | :--- |
| **Python + FastAPI + Pillow (Chosen)** | **Selected** | ~150 MB image, ~50 MB RAM; native 1-bit dual canvases (`fontmode="1"`) eliminate red-edge anti-aliasing halos; `img.tobytes()` exports raw 48 KB planes directly; instant `/preview.png` browser iteration; fast async polling with `httpx`. |
| Python + Jinja2 SVG (`resvg`) + Pillow | Alternative | Slightly larger (~180 MB) and more declarative for vector shapes, still low RAM, but extra indirection for pixel-exact text wrapping. |
| TypeScript/Node + Satori + `resvg-js` | Alternative | Good Flexbox ergonomics (~180 MB / ~70 MB RAM), but still needs strict thresholding/two-pass masking to avoid red-edge artifacts. |
| HTML/CSS + Playwright/Chromium | Rejected | ~1.1 GB image and ~350–500 MB RAM; heavy on a Raspberry Pi sharing memory with Home Assistant; font smoothing creates muddy 1-bit text. |
| Go / Rust (`gg` / `tiny-skia`) | Rejected | Tiny footprint (~20–30 MB), but slower UI/typography iteration and more boilerplate for a single dashboard. |
| Server JSON + ESP32 Fat Client | Rejected | Layout tweaks, German glyph ranges, and wrapping fixes require recompiling/flashing C++ firmware on a deep-sleeping device. |
| ESPHome (`online_image` or Lambda) | Rejected | ~2.5–3× higher energy per wake (Wi-Fi stays on during ~18 s refresh + HA API handshake), awkward deep-sleep OTA, and HA `weather.get_forecasts` workarounds. |

### 2.3 Battery Budget — 2000 mAh LiPo (~1800 mAh usable)
- **Deep-sleep baseline:** ~`80 µA` (`~1.92 mAh/day`).
- **Active wake costs:**
  - Unoptimized (Wi-Fi on during 18 s refresh): `~0.83 mAh/refresh`.
  - Optimized (static IP + RTC BSSID, Wi-Fi OFF before refresh, CPU idle): `~0.29 mAh/refresh`.
  - Ultra-optimized (+ ESP32-S3 light-sleep waiting on `BUSY` GPIO4): `~0.15 mAh/refresh`.
  - `304 Not Modified` skip-refresh wake: `~0.06 mAh/wake` (~80% savings + avoids screen flashing).
- **Schedule Load:** ~`60` wakes/weekday, ~`34` wakes/weekend (~`52` wakes/day average).
- **Expected Runtime:** **~4–6 months per charge** with optimized firmware + `ETag`/`304` skips.
- **Low-Battery Cutoff:** At `< 3.35 V`, render a red `"Akku leer — bitte laden"` banner once and sleep 24 h (protecting the LiPo from over-discharge and avoiding mid-flash freeze).

---

## 3. Refresh Schedule (`Europe/Berlin`, DST-Safe)

All sleep calculations run server-side using `zoneinfo.ZoneInfo("Europe/Berlin")` so CET/CEST transitions are handled automatically without reflashing the ESP32:

| Window | Days | Cadence | Boundary Behavior |
| :--- | :--- | :--- | :--- |
| **`06:00–08:30`** | Mon–Fri | Every **5 min (`300 s`)** | Aligned to next 5-min mark; clamped so `08:25` wake transitions cleanly to `08:30`. |
| **`08:30–23:00`** | Mon–Fri | Every **30 min (`1800 s`)** | Aligned to next 30-min mark; clamped to `23:00`. |
| **`06:00–23:00`** | Sat–Sun | Every **30 min (`1800 s`)** | Aligned to next 30-min mark; clamped to `23:00`. |
| **`23:00–06:00`** | Every day | **Deep sleep** | Single sleep targeting **`06:00:05`** next morning. |

- **Hardware guardrail:** Minimum computed sleep is clamped to **`180 s`** (Waveshare's recommended minimum refresh interval). Manual `KEY0` button wakes bypass the timer immediately.
- **Background polling cadence on Pi:**
  - HA sensors + DWD warnings: every `2 min`
  - DWD forecasts (`daily` + `hourly`): every `15 min`
  - DB OpenBoards S8 departures: every `1 min` during active hours, paused `23:00–05:55` (resumes 5 min before the `06:00` wake so data is warm in RAM).

---

## 4. Data Sources & Integration Contracts

### 4.1 Home Assistant REST API
- **Networking:** `eink-server` reaches HA via `HA_BASE_URL` (e.g., `http://host.docker.internal:8123` if HA uses `network_mode: host`) with `Authorization: Bearer <HA_TOKEN>`.
- **Living Room Sensors + Device Names (Single `POST /api/template` call):**
  - Renders a structured JSON payload returning each entity's `state`, `unit_of_measurement`, and **actual Device Registry name** via:
    `{{ device_attr(entity_id, 'name_by_user') or device_attr(entity_id, 'name') }}`
  - Avoids duplicating human-readable sensor names in config.
  - Covers: 1 main room temperature entity + 3 radiator thermostat pairs (temperature entity + humidity entity).
- **DWD Weather Forecast (`Heute` & `Morgen`):**
  - **Modern HA 2024.3+ requirement:** `.attributes.forecast` was removed from `weather.*` entities. Must call:
    ```http
    POST /api/services/weather/get_forecasts?return_response=true
    Content-Type: application/json

    {"entity_id": "<HA_DWD_WEATHER_ENTITY>", "type": "daily"}
    ```
    and again with `"type": "hourly"`.
  - Omitting `?return_response=true` returns HTTP `400`.
  - Combines daily summary (condition, min/max, precipitation, wind, sunshine duration if available) with hourly aggregation (peak gusts, rain probability/amount, sunshine/cloudiness) for maximum precision.
- **DWD Weather Warnings (`dwd_weather_warnings` integration):**
  - `GET /api/states/<HA_DWD_WARNINGS_ENTITY>`
  - Parses `state` (`warning_count`), highest `warning_N_level` (`0–4`), `warning_N_headline`, `warning_N_start`, `warning_N_end`.
- **Optional ESP32 Telemetry Back to HA:**
  - When `HA_TELEMETRY_WEBHOOK_ID` is configured, `eink-server` forwards ESP32 header telemetry (`battery_v`, `rssi`, `wake_reason`) to HA's webhook endpoint for battery history graphs and low-battery alerts (preferring webhook/trigger template sensors over ephemeral `POST /api/states`).

### 4.2 DB OpenBoards API v1 (Sole S-Bahn Source — No Fallback)
- **Station:** Neugilching — EVA **`8004249`**, DS100 **`MNGH`** (regular eastbound track: `Gleis 2`, next stop eastbound: **Gilching-Argelsried**; regular westbound track: `Gleis 1`, next stop westbound: **Weßling**).
- **Endpoint:** `POST https://apis.deutschebahn.com/db-api-marketplace/apis/open-boards/v1/departures`
- **Headers:** `DB-Client-ID`, `DB-Api-Key`, `Accept: application/json`, `Content-Type: application/json` (verified HTTPS / TLS 1.2+).
- **Request Body:**
  ```json
  {
    "stopPlaceOrStation": { "evaNumbers": ["8004249"] },
    "timeWindow": { "timeStart": "<now UTC ISO-8601>", "timeEnd": "<now + 3h UTC ISO-8601>" },
    "transportTypes": ["CITY_TRAIN"],
    "noCancellations": false,
    "maxViaStops": 10,
    "sortBy": "TIME_SCHEDULE",
    "languages": ["deu"]
  }
  ```
- **Why DB OpenBoards v1 (and why others were rejected):**
  - **DB Timetables API v1 (legacy XML):** Deprecated in November 2026; closed to new subscriptions (shutdown ~mid-2027).
  - **Legacy DB HAFAS (`mgate.exe`, `pyhafas`, `v6.db.transport.rest`):** Permanently discontinued by DB.
  - **DB Vendo / `bahn.de` web API:** Unofficial and guarded by Akamai WAF (`403`), fragile for unattended 24/7 operation.
  - **geOps API:** S-Bahn München high-frequency live feed is proprietary to DB; requires manual email approval for non-commercial eval only.
  - **No fallback API:** Explicit project decision to rely solely on DB OpenBoards v1 (official primary source directly from DB Regio / InfraGO).
- **Eastbound S8 Filtering Rules (Critical):**
  1. **Do NOT** filter by a hardcoded destination whitelist (`Flughafen` / `Ostbahnhof`) — during disruptions, eastbound S8 trains frequently terminate early at **Pasing**, **München Hbf**, **Germering-Unterpfaffenhofen**, **Leuchtenbergring**, **Johanneskirchen**, or **Ismaning**.
  2. **Do NOT** filter solely by `platform == "2"` — single-track operation can route eastbound trains to **Gleis 1**.
  3. **Robust direction filter:** Keep departures where `viaStops` contains `Gilching-Argelsried`, `Germering-Unterpfaffenhofen`, or `Pasing`, **or** exclude westbound destinations (`Weßling`, `Steinebach`, `Seefeld-Hechendorf`, `Herrsching`).
  4. Extract the next **3** departures with: scheduled time, forecast time, delay (minutes), `cancelled` flag, actual vs. planned destination (early-termination detection via skipped/cancelled `viaStops`), platform change flag (deviation from `Gleis 2`), and deduplicated delay/disruption messages.
- **No-Fallback Failure Handling:** If DB OpenBoards fails, Climate and Weather continue rendering normally. Once cached S-Bahn data is **`> 15 min` old**, never display old departure times as live — replace/flag them with Red **`S-Bahn-Daten veraltet (HH:MM)`**.
- **Schema Verification Note:** In Milestone 5, capture one real anonymized response from the user's DB OpenBoards subscription as a test fixture to confirm exact nested JSON field paths.

### 4.3 ESP32 ↔ Pi Wire Protocol *(Frozen Contract)*

All endpoints allow **`GET` only**; any other HTTP method returns **`405 Method Not Allowed`** with `Allow: GET`. Every response carries `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Content-Security-Policy: default-src 'none'; img-src 'self'; frame-ancestors 'none'`, `Permissions-Policy: camera=(), microphone=(), geolocation=()`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store`.

#### Binary Frame Format (`96,000 bytes`)
- **Layout:** Two contiguous raw 1-bit planes:
  - Bytes `0..47,999` (`48,000 B`): **Black plane**
  - Bytes `48,000..95,999` (`48,000 B`): **Red plane**
- **Geometry:** `800 × 480` px, row-major top-to-bottom (`y = 0..479`, `100 bytes/row`).
- **Bit Packing:** MSB-first left-to-right within each byte (`bit 7 = x`, `bit 0 = x + 7`).
- **Polarity (Active-Low):** `0` = ink active (Black or Red), `1` = white / no ink — matches `GxEPD2_750c_Z08::writeImage(buf, buf + 48000, 0, 0, 800, 480, false, false, false)` directly.
- **Mutual Exclusion:** `red == 0` always forces `black = 1` so no pixel is active on both planes simultaneously.

#### Endpoints

| Endpoint | Auth | Request Headers | Response |
| :--- | :--- | :--- | :--- |
| **`GET /api/v1/frame`** | `X-API-Key` required | Optional: `If-None-Match` (`*`, `"<hex>"`, or `W/"<hex>"`, 16–64 hex chars), `X-Battery-V` (`2.5..4.5`), `X-RSSI` (`-120..0`), `X-Wake-Reason` (`timer\|button\|boot\|unknown`) | **`200 OK`**: `application/octet-stream`, exact `96,000 B`, headers `ETag`, `X-Sleep-Seconds` · **`304 Not Modified`**: empty body, headers `ETag`, `X-Sleep-Seconds` |
| **`GET /api/v1/dashboard`** | `X-API-Key` or HTTP Basic Auth *(any username, password = `EINK_API_KEY`)* | Optional: `If-None-Match` | **`200 OK`**: `application/json` structured data for everything rendered on the image (`rendered_at`, `is_offline`, `battery`, `climate`, `sbahn`, `weather`), headers `ETag`, `X-Sleep-Seconds` · **`304 Not Modified`** |
| **`GET /preview.png`** | `X-API-Key` or HTTP Basic Auth *(any username, password = `EINK_API_KEY`)* | Optional: `If-None-Match` | **`200 OK`**: `image/png`, `800 × 480` RGB PNG using strictly `#FFFFFF`, `#000000`, `#D02020`, headers `ETag`, `X-Sleep-Seconds` |
| **`GET /api/v1/debug/state`** | `X-API-Key` or HTTP Basic Auth *(any username, password = `EINK_API_KEY`)* | — | **`200 OK`**: `application/json` sanitized snapshot (`etag`, `sleep_seconds`, `rendered_at`, `backends`, `last_telemetry`, `state` — zero secrets) |
| **`GET /health`** | Unauthenticated *(rate-limited)* | — | **`200 OK`**: `{"status": "ok"}` (for Docker healthchecks) |

#### Status Codes
- **`200 OK`** — Frame, preview PNG, debug JSON, or health payload returned.
- **`304 Not Modified`** — `If-None-Match` matches the current strong `ETag`; ESP32 skips the 16–20 s EPD refresh.
- **`401 Unauthorized`** — Missing or invalid `X-API-Key` (verified with constant-time `hmac.compare_digest`).
- **`405 Method Not Allowed`** — HTTP method other than `GET`.
- **`422 Unprocessable Entity`** — Malformed or out-of-range telemetry or `If-None-Match` headers.
- **`429 Too Many Requests`** — Per-IP sliding-window rate limit exceeded (`Retry-After: 60`).

#### Semantic `ETag` vs. `Stand: HH:MM`
- The semantic fingerprint hashes normalized meaningful state (`room_temp` rounded to `0.1 °C`, `radiator_temp` to `0.5 °C`, `humidity` to `1 %`, S8 departures/delays/disruptions or `"stale"` marker, weather summary, warning state, `battery_pct` bucketed to `5 %`, `is_offline`) — deliberately excluding `rendered_at` and raw fetch timestamps.
- The server re-renders and updates `Stand: HH:MM` only on initial boot, when the semantic fingerprint changes, **or** when `≥ 60 min` have elapsed since the last render. The HTTP `ETag` is the quoted strong SHA-256 hex digest of the rendered `96,000 B` frame (`"<64-hex>"`).

---

## 5. German UI/UX & 3-Color Visual Specification

### 5.1 Orientation & Concept A Grid (`800 × 480` Landscape)
Chosen over Portrait (`480 × 800`) and 2×2 Quadrant because Landscape fits German compound disruption words cleanly, gives `Heute` + `Morgen` generous room, matches living-room picture-frame proportions, and **isolates S-Bahn alerts (left column) from DWD warnings (right column)** so both can appear simultaneously without colliding.

```text
+------------------------------------------------------------------------------+
| Di, 23. Dez                                    Stand: 14:15   [####] 84 %    |  y: 12..42  (30px)
+==============================================================================+  y: 44 (2px rule)
|  WOHNZIMMER                               |  [HEUTE]      Wechselnd bewölkt  |
|  Raumtemperatur                           |    .-.                           |
|                                           |  -(   )-   14° / 5°              |
|     21,4 °C                               |   (___)                          |
|                                           |  Regen:  70 % · 3,4 mm           |  Right Col:
|  - - - - - [|||] HEIZKÖRPER - - - - - -   |  Wind:   24 km/h (Böen 42)       |  344px wide
|  Fenster       Balkon        Sofa         |  Sonne:  4,5 Std.                |  (x: 444..788)
|  23,1 °C       22,8 °C       22,4 °C      |----------------------------------|
|  (o) 48 %      (o) 49 %      (o) 51 %     |  [MORGEN] (Mi)    Leichter Regen |
|===========================================|    .-.                           |
|  [ S8 ] Neugilching → München             |   (   )    11° / 3°              |
|                                           |    ' '                           |
|  14:23   +5    Flughafen                  |  Regen:  85 % · 6,2 mm           |
|  14:43         Flughafen                  |  Wind:   18 km/h (Böen 34)       |
|  15:03  [Fällt aus]  Ostbahnhof           |  Sonne:  1,2 Std.                |
|  |! STÖRUNG: Stammstrecke Verspätungen    |                                  |
|  |  bis 15 Min. S8 tlw. nur bis Ostbf.    |                                  |
+------------------------------------------------------------------------------+
   Left Col: 416px wide (x: 12..428)          ^ 2px vertical rule at x: 436
```

| Zone | Coords (`x, y`) | Size (`W × H`) | Notes |
| :--- | :--- | :--- | :--- |
| Outer Safe Margin | all edges | `12 px` | Protects against Waveshare bezel clipping |
| Top Status Bar | `12, 12` | `776 × 30 px` | Date left, `Stand: HH:MM` + Battery right; `2 px` rule at `y=44` |
| Left — Climate Hero | `12, 50` | `416 × 106 px` | `WOHNZIMMER` / `Raumtemperatur` + `66 px` Bold temp |
| Left — Radiator Strip | `12, 156` | `416 × 88 px` | `1 px` dotted hairline + radiator icon + `HEIZKÖRPER`; 3 cols × `136 px` |
| Left — Divider | `12, 248` | `416 × 2 px` | Solid `2 px` black rule |
| Left — S-Bahn S8 | `12, 254` | `416 × 214 px` | Header (`30 px`) + 3 departures (`3 × 38 px`) + Disruption box (`64 px`, expands to `102 px` dropping 3rd train) |
| Center Vertical Rule | `436, 46` | `2 × 422 px` | `8 px` gutter each side |
| Right — Weather Heute | `444, 50` | `344 × 204 px` | Badge + condition, `60 × 60` icon + `max° / min°`, 3 metric rows |
| Right — Weather Morgen | `444, 264` | `344 × 204 px` | Identical layout (`10 px` gap + `1 px` divider at `y=259`) |
| Right — DWD Warning Slot | `444, 50` | `344 × 42 px` | Only when active; compacts Heute/Morgen to `180 px` each |

### 5.2 Separating Main Room Temp from Warmer Radiator Sensors
1. **3.5:1 Scale Ratio:** Main room temp at `66 px` Bold vs. radiator temps at `18 px` Medium.
2. **Spatial Isolation:** `1 px` dotted separator (`1 px` on, `2 px` off) isolates radiators as secondary diagnostics.
3. **Explicit Label & Icon:** `[|||] HEIZKÖRPER` glyph explains why readings run warmer than ambient.
4. **Zero Red on Warm Radiator Readings:** Reserve Red strictly for comfort-range humidity anomalies (`< 35 %` or `> 65 %`).

### 5.3 3-Color Ink Budget (~70% White / ~25% Black / ≤5% Red)
- **White:** Calm canvas and generous whitespace.
- **Black:** Primary structure, normal values, icons, `1–2 px` dividers.
- **Inverted Black Box + White Text:** Neutral structural anchors (`[ S8 ]` normal badge, `[ HEUTE ]` pill vs. outlined `[ MORGEN ]`). Use Bold `≥ 15–16 px` inside inverted pills so ink spread keeps counters open.
- **Red (Exceptions & Alerts ONLY):**
  - S-Bahn delays **`≥ +3 Min`** (`+1`/`+2` stay Black to prevent false urgency).
  - **`Fällt aus`** + strikethrough on cancelled departure time.
  - Shortened terminus (e.g., `nur Ostbf`, `nur Pasing`) and unexpected platform change (not `Gleis 2`).
  - Active S-Bahn `STÖRUNG` left accent bar (`4 px`) + `▲` icon.
  - DWD Weather Warnings (Level 1: thin Black border + Red `▲`; Level 2: `2 px` Red border + Red `[ WARNUNG ]`; Level 3–4: **solid Red banner + White Bold text**).
  - Indoor humidity `< 35 %` or `> 65 %`.
  - Low battery (`< 20 %`), stale data (`> 15 min` S-Bahn / `> 2× refresh` global), or `OFFLINE`.

### 5.4 Typography & Rendering Rules
- **Fonts:** `Roboto` or `IBM Plex Sans` (Regular, Medium, Bold) with full German glyphs (`ÄÖÜäöüß°·→–—`) and tabular numerals. Avoid Thin/Light weights and serif fonts.
- **Scale:** Hero `64–68 px` Bold · Weather max `36–40 px` Bold · Next S8 / min / `+5` `24–28 px` Bold · Radiator / 2nd–3rd S8 / destination `18–22 px` · Metrics / labels `16–18 px` · Metadata / disruption body `14–15 px` · **Hard minimum: `14 px`**.
- **Dual-Plane Crispness:** Render directly on two native 1-bit Pillow canvases (`Image.new("1", (800, 480), 1)`) with `draw.fontmode = "1"` (zero anti-aliasing, zero dithering on UI/text). `red` masks out `black` so no pixel is active on both planes.
- **Icons:** Solid or bold-stroke (`≥ 2 px`) monochrome icons. Keep normal weather icons pure Black; reserve Red accents for hazards (lightning bolt, frost/warning triangle).

### 5.5 Dynamic Edge States
- **Normal S-Bahn:** 3 departures, calm whitespace below (punctual trains leave delay column empty).
- **Short Disruption (`≤ 85 chars` / 2 lines):** 3 tightened departures + 2-line disruption box.
- **Long Disruption (`> 85 chars` / 3+ lines):** Auto-drop 3rd departure to show 2 trains + 3 lines (~135 chars); strip boilerplate (*"Sehr geehrte Fahrgäste"*, *"S-Bahn München:"*) and abbreviate (`Schienenersatzverkehr` → `SEV`, `Ostbahnhof` → `Ostbf`, `Hauptbahnhof` → `Hbf`, `Minuten` → `Min.`).
- **Nighttime / `Betriebsruhe` (~01:30–04:30):** Centered moon/clock icon + `Betriebsruhe` + next morning's first S8 time (if available).
- **Stale / Outage:** Partial DB OpenBoards outage keeps Climate & Weather live and marks S-Bahn box Red (`S-Bahn-Daten veraltet (HH:MM)` after 15 min). Global offline keeps last valid image (except stale S-Bahn guardrail) and stamps Top Bar Red (`▲ OFFLINE · Stand: HH:MM`).
- **Low Battery:** `< 20 %` turns battery icon & `%` Red; `< 10 %` shows `▲ Akku laden! (X %)`; `< 3.35 V` halts refreshes with static `"Akku leer — bitte laden"`.

### 5.6 German Formatting (DIN 5008)

| Element | Format / Copy |
| :--- | :--- |
| Decimal comma & units | `21,4 °C`, `3,4 mm`, `4,5 Std.`, `48 %`, `24 km/h` (weather hero omits `C`: `14° / 5°`) |
| Date & 24h time | `Di, 23. Dez` · `Stand: 14:15` · `07:05` |
| Living room labels | `WOHNZIMMER` / `Raumtemperatur` · `HEIZKÖRPER` → HA device names (truncate gracefully if long) |
| S-Bahn header & status | `[ S8 ] Neugilching → München` · `+5` · `Fällt aus` · `nur Ostbf` · `SEV` · `Betriebsruhe` |
| Weather headers & metrics | `[HEUTE]` · `[MORGEN] (Mi)` · `Regen: 70 % · 3,4 mm` (or `Trocken` / `Regen: 0 %`) · `Wind: 24 km/h (Böen 42)` · `Sonne: 4,5 Std.` |
| System states | `Stand: 14:15`, `Offline`, `Daten veraltet`, `Akku laden!`, `Keine Verbindung` |

---

## 6. Security & Hardening Design

- **Secrets Management:** `EINK_API_KEY` is always required on startup (fail-closed). `HA_TOKEN` (with `HA_*` settings) and `DB_CLIENT_ID` + `DB_API_KEY` are loaded strictly from environment variables / Docker `.env` and required (fail-closed) whenever their respective backend integration is configured — allowing `eink-server` to run standalone serving a no-data image when one or both backends are unconfigured. No hardcoded keys or literal fallback defaults. Secrets are never logged.
- **Authentication & Rate Limiting:** All data endpoints (`/api/v1/frame`, `/preview.png`, `/api/v1/debug/state`) require `X-API-Key` verified with constant-time `hmac.compare_digest` and per-IP rate limiting. `/health` returns only `{"status": "ok"}`.
- **HTTP Hardening:** Allow-list `GET` only; emit `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Content-Security-Policy: default-src 'none'; img-src 'self'`, `Permissions-Policy: camera=(), microphone=(), geolocation=()`, and `Cache-Control: no-store`. No wildcard CORS.
- **Input & Upstream Sanitization:** Validate ESP32 telemetry headers (`X-Battery-V`, `X-RSSI`, `X-Wake-Reason`, `If-None-Match`) with strict Pydantic bounds/regex. Strip control characters and enforce max lengths on untrusted HA/DB text before rendering or logging.
- **Transport & Local Testing:** All outbound DB OpenBoards requests enforce verified HTTPS (TLS 1.2+). Local dev and test servers bind strictly to `127.0.0.1` (never `0.0.0.0` outside Docker).
  - `TODO(security)`: ESP32 → Pi on the private home LAN uses plain HTTP with `X-API-Key` to save ~500 ms TLS handshake battery overhead per wake. To enforce TLS on LAN as well, place `eink-server` behind a local HTTPS reverse proxy (e.g., Caddy or Nginx) with a trusted local CA certificate pinned in the firmware.
- **Container Hardening:** Non-root user, read-only root filesystem (writable `/tmp` only), pinned dependencies scanned before installation.
