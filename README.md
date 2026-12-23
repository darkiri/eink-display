# E-Ink Living Room Dashboard (Gilching / München)

A battery-powered **7.5" 3-color (Black, White, Red) German e-ink dashboard** displaying live living-room climate, Munich S-Bahn **S8** departures from **Neugilching**, and **DWD** weather forecasts and warnings.

## What It Shows

- **Wohnzimmer (Living Room Climate):** Primary room thermostat temperature plus 3 radiator-adjacent thermostats (temperature & humidity), labeled using their **Home Assistant device names**.
- **S-Bahn S8 (Neugilching → München):** Next 2–3 eastbound departures with live delays, cancellations (`Fällt aus`), early terminations (e.g., `nur Ostbf`), platform changes, and disruption messages (`STÖRUNG` / `SEV`).
- **Wetter (DWD):** Detailed **Heute** and **Morgen** forecasts (condition icon, min/max temperature, rain probability & mm, wind & gusts, sunshine hours) plus active **DWD Amtliche Warnungen**.
- **Status:** Update timestamp (`Stand: HH:MM`), 2000 mAh LiPo battery level, and stale/offline indicators.

## Hardware & Software Stack

| Component | Selection |
| :--- | :--- |
| **Display** | Waveshare 7.5" e-Paper (B) V2/V3 — `800 × 480`, Black / White / Red (3-color, 1-bit per plane) |
| **MCU Board** | Seeed Studio XIAO ePaper Display Board **EE04** (XIAO ESP32-S3 Plus, 8 MB PSRAM, 16 MB Flash) |
| **Power** | 2000 mAh LiPo battery (~4–6 months expected runtime per charge on smart schedule) |
| **Backend Server** | Raspberry Pi Docker container (`eink-server`) — **Python 3.12 + FastAPI + Pillow** |
| **Home Automation** | Existing Home Assistant Docker container (sensors + DWD forecast & warnings) |
| **S-Bahn Data** | **DB OpenBoards API v1** (sole source, no fallback) — EVA `8004249` (`MNGH`) |
| **Firmware** | **PlatformIO C++** thin client using `GxEPD2` (`GxEPD2_750c_Z08`) |

## Architecture Overview

```text
[Home Assistant (Docker)] <--REST--> [eink-server (Docker: FastAPI + Pillow)] <--HTTPS--> [DB OpenBoards v1]
                                        ├─ Async pollers (HA/DWD, S-Bahn S8)
                                        ├─ Dual 1-bit renderer (800x480 B/W + Red = 96 KB)
                                        ├─ RAM frame cache + semantic ETag (<15 ms response)
                                        ├─ GET /api/v1/frame  (200 bin / 304 + X-Sleep-Seconds)
                                        └─ GET /preview.png   (browser layout preview)
                                                    ▲
                                                    │ Local Wi-Fi (HTTP + X-API-Key)
                                                    ▼
                                     [XIAO EE04 (ESP32-S3) + 2000 mAh LiPo]
                                        ├─ Static IP + RTC BSSID fast-connect
                                        ├─ Wi-Fi OFF before ~16–20 s EPD refresh
                                        ├─ Light-sleep waiting on BUSY + KEY0 instant wake
                                        └─ Deep sleep (~50–100 µA) for X-Sleep-Seconds
```

## Layout Preview (`800 × 480` Landscape — Concept A)

```text
+------------------------------------------------------------------------------+
| Di, 23. Dez                                    Stand: 14:15   [####] 84 %    |
+==============================================================================+
|  WOHNZIMMER                               |  [HEUTE]      Wechselnd bewölkt  |
|  Raumtemperatur                           |    .-.                           |
|                                           |  -(   )-   14° / 5°              |
|     21,4 °C                               |   (___)                          |
|                                           |  Regen:  70 % · 3,4 mm           |
|  - - - - - [|||] HEIZKÖRPER - - - - - -   |  Wind:   24 km/h (Böen 42)       |
|  Fenster       Balkon        Sofa         |  Sonne:  4,5 Std.                |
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
```

## Planned Repository Structure

```text
eink-display/
├── README.md                 # Project overview & quick start
├── DESIGN.md                 # Complete technical, UI/UX, API, hardware & security spec
├── MILESTONES.md             # Progress tracker, completed work & next steps
├── AGENTS.md                 # Guidelines & invariants for AI coding sessions
├── .env.example              # Environment variable template (no real secrets)
├── .gitignore                # Git ignores for Python, PlatformIO, secrets, previews
├── docker-compose.yml        # (Milestone 4) eink-server deployment alongside HA
├── server/                   # (Milestones 1–4) Python 3.12 + FastAPI + Pillow backend
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── assets/               # Fonts & crisp 1-bit icons
│   ├── app/                  # Config, schedule, API clients, renderer, cache, telemetry
│   └── tests/                # Fixtures & pytest suite
└── firmware/                 # (Milestone 5) PlatformIO C++ thin client for XIAO EE04
    ├── platformio.ini
    ├── include/              # pins.h & config.h.example
    └── src/main.cpp
```

## Documentation

- [DESIGN.md](DESIGN.md) — Full architecture, hardware pinout, DB OpenBoards & HA contracts, German UI/UX rules, battery budget, and security design.
- [MILESTONES.md](MILESTONES.md) — Milestone plan, what is already done, and next steps.
- [AGENTS.md](AGENTS.md) — Conventions, non-negotiable invariants, and verification commands for future sessions.

## Prerequisites Checklist

Before wiring live data and hardware (Milestones 2 & 5), prepare:

- [ ] **DB API Marketplace account** (`developers.deutschebahn.com`) with an app subscribed to **OpenBoards** (`DB-Client-ID` and `DB-Api-Key`).
- [ ] **Home Assistant Long-Lived Access Token** and base URL reachable from the `eink-server` container.
- [ ] **Home Assistant entity IDs:**
  - 1 main living-room temperature sensor entity
  - 3 radiator thermostat pairs (temperature + humidity entity IDs; human-readable names come automatically from HA device names)
  - DWD `weather.*` entity and `sensor.dwd_weather_warnings_*` entity
- [ ] **EE04 Hardware Jumper Check:** Confirm the board jumpers are configured for the **24-pin FPC** connector and **`0.47 Ω` RESE** current-sense resistor before powering the Waveshare 7.5" (B) panel.
- [ ] **Network details** (for Milestone 5): Wi-Fi credentials, optional static IP for the ESP32, and the Pi's LAN IP/hostname.

*(Copy `.env.example` to `.env` once ready — never commit `.env` or `firmware/include/config.h`.)*
