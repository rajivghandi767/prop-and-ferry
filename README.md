# ✈️⛴️ Prop & Ferry

**Prop & Ferry** is a full-stack Caribbean travel aggregator and proof-of-concept application designed to bridge the gap between major international airline routes and regional airlines (Liat20, Winair, interCaribbean) and island-hopping ferries (like FRS Express).

As an aviation nerd born in Dominica and residing in NYC, I built this application to solve a personal pain point: many Caribbean destinations lack direct international flights, requiring complex, unlinked transfers between planes and ferries. This application automatically maps and stitches these disparate transit networks together, surfacing overnight-aware connections and providing a unified booking interface.

**🌍 [View the Live Demo: prop-ferry.rajivwallace.com](https://prop-ferry.rajivwallace.com)**

## ⚠️ Proof of Concept Disclaimer

This application is a Proof of Concept (POC) built to demonstrate complex system architecture, in-memory graph traversal, and aggregator quota governance. It is actively maintained as an engineering portfolio piece.

While the data powering the frontend is sourced **live** via the Duffel REST API and automated web scrapers, **the booking window is intentionally restricted to a 3-to-4-day rolling forecast** (4 days on Wednesday, 3 days on Sunday). This constraint is a deliberate engineering tradeoff designed to stay well within aggregator free-tier allowances and prevent excess search surcharges while keeping the core routing logic fully functional for demonstration.

---

## 📑 Table of Contents

- [🚀 Tech Stack](#-tech-stack)
- [🧠 Core Architecture & Features](#-core-architecture--features)
  - [1. In-Memory Graph Traversal](#1-in-memory-graph-traversal-the-stitcher)
  - [2. Backend API & Redis Caching](#2-backend-api--aggressive-redis-caching)
  - [3. Dual-Source ETL Pipeline](#3-dual-source-etl-pipeline)
  - [4. Showcase Corridor Cards](#4-showcase-corridor-cards)
  - [5. Sliding Window Calendar](#5-sliding-window-calendar--available-date-enforcement)
- [📉 System Design: Free-Tier Sustainability & Look-to-Book Governance](#-system-design-free-tier-sustainability--look-to-book-governance)
- [🔄 Architecture Shift: The Amadeus Deprecation](#-architecture-shift-the-amadeus-deprecation)
- [⚙️ CI/CD & Monitoring](#️-cicd--monitoring)
- [💻 Local Development](#-local-development)
- [📫 Contact](#-lets-connect)

---

## 🚀 Tech Stack

**Frontend:**

- React 19 & TypeScript (Strict Type-Checked ESLint & Vitest across `src/` and test suites)
- Tailwind CSS v4 (Custom UI with Dark/Light mode & deduplicated portfolio metadata hooks)
- Vite

**Backend:**

- Django & Django REST Framework (DRF)
- Python 3.14 with strict static typing (`mypy`, `django-stubs`, `djangorestframework-stubs`)
- uv (Deterministic Package & Dependency Management)
- PostgreSQL & Redis (Isolated container network)
- BeautifulSoup4 (Ferry Web Scraping)
- Duffel REST API (Flight Data)

**Infrastructure & CI/CD:**

- Self-hosted on a Raspberry Pi 4B (DietPi OS) within a Ubiquiti UniFi segmented network
- Docker & Docker Compose (Consolidated multi-stage `prop-ferry-nginx` serving built SPA assets directly and reverse-proxying `/api/` to `prop-ferry-backend`)
- GitHub Actions (Automated CI/CD Deployments) & Containerized `prop-ferry-scheduler` (Automated ETL Pipelines)
- HashiCorp Vault (Secrets Management)
- Nginx Proxy Manager & Cloudflare (Ingress & Reverse Proxy)
- Prometheus, Grafana, & Discord Webhook Alerts

---

## 🧠 Core Architecture & Features

### 1. In-Memory Graph Traversal (The "Stitcher")

Rather than relying on computationally expensive recursive SQL queries, `RouteViewSet.search()` pulls normalized route data and maps hub topologies in memory using alias expansion (`hub_alias_map` and `expanded_hubs`). Under a **Smart Server / Dumb Client** architecture, `ItineraryLegSerializer` and `LocationSerializer` compute all authoritative transit metadata on the server (`layover_text`, `is_sold_out`, `transport_badge`), while `GET /api/config/` serves the active sliding window bounds, default date, gateway list, and showcase corridors so the React frontend carries zero domain scheduling logic. *(As a deliberate UX latency tradeoff, the origin/destination combobox filters the ~25-row `/api/locations/` reference catalog client-side to avoid per-keystroke round-trips on edge Raspberry Pi hardware.)* The stitcher natively understands overnight delays, dynamically flagging connections that require a hotel stay before an onward ferry transfer. Multi-leg itineraries are assembled by pairing Leg 1 (international gateway → Caribbean hub) with Leg 2 (hub → Dominica, either via flight or ferry), with timing constraints enforced per mode (minimum 2-hour plane-to-ferry connection window).

### 2. Backend API & Aggressive Redis Caching

Prop & Ferry calculates multi-leg travel itineraries by stitching together intersecting flights and marine sailings. Because computing dynamic routing with overnight layover logic is computationally expensive, the Backend API is heavily optimized and hardened:

- **Pre-Serialization Caching:** Instead of caching raw Django HTTP responses (which breaks Django REST Framework serialization and CORS), the app intercepts requests at the view level and caches raw Python dictionary payloads in Redis. 
- **Versioned Search Results:** Complex route calculations and available-date lookups embed a namespace version token (`prop_search_{version}_{origin}_{destination}_{date}_{transport_filter}`), delivering memory-served hits for repeated queries while allowing `O(1)` post-ETL invalidation immediately after `fetch_duffel_routes` and `scrape_ferries` finish.
- **Static Reference Caching & Signal Invalidation:** High-volume initialization endpoints (`/api/locations/`, `/api/carriers/`, and `/api/config/`) are cached for 1 hour in Redis, and `post_save`/`post_delete` signals on `Location`, `Carrier`, and `Route` invalidate stale reference and search keys after transaction commit without touching sessions or rate-limit counters.
- **Endpoint Hardening & Rate Limiting:** Issue and feedback submissions (`ReportedIssueViewSet` at `POST /api/reports/`) are locked to `POST`-only with DRF `ScopedRateThrottle` (`20/hour`) and strict `1000`-character message length enforcement.

### 3. Dual-Source ETL Pipeline

The database is actively maintained by two distinct, automated scrapers triggered by the containerized `prop-ferry-scheduler` service:

- **The Flight Scraper:** Interfaces with the Duffel REST API to pull active schedules, pricing, and seat availability. Employs proactive window-reset throttling (`ratelimit-remaining` + RFC 2616 `ratelimit-reset` HTTP-date parsing), baseline request pacing (`0.5s`), and bounded retries ($\le 3$ attempts) for HTTP 429, transient `5xx`, and network errors.
- **The Ferry Scraper:** Uses `requests` and `BeautifulSoup` to scrape, parse, and persist FRS-Express ferry schedules into Django `Route` and `Sailing` models (later serialized into `ApiLeg` payloads by `ItineraryLegSerializer`), with status/snippet logging, baseline pacing, and bounded exponential backoff retries across transient HTTP `429`/`5xx`/Cloudflare `52x` failures.

### 4. Showcase Corridor Cards

Four verified routes are surfaced as 1-click corridor cards, allowing immediate transit-stitching demos without manual input. Each card is cross-referenced against the backend's `GATEWAY_ROUTES` config for badge and description accuracy:

| Route | Badge | Routing Pattern |
|---|---|---|
| 🗽 New York → Dominica | `Nonstop or Stitched` | United nonstop (EWR, Wed/Sat) or stitched via ANU / SXM |
| 🏖️ Miami → Dominica | `Direct / Feeder` | American Airlines direct or via SJU / SXM |
| 🥐 Paris → Dominica | `Flight + Ferry` | Air France / Air Caraïbes via PTP or FDF + L'Express des Îles ferry |
| 🇬🇧 London → Dominica | `Stitched Flight` | British Airways via Antigua (ANU) or Bridgetown (BGI) |

Sold-out flight legs are surfaced with availability warnings and a "Check Standby" CTA rather than being silently filtered from results.

### 5. Sliding Window Calendar & Available-Date Enforcement

The date picker is pre-populated with only the dates known to have active routes for the selected origin/destination pair, sourced from a dedicated `/available-dates` endpoint alongside server-computed `window_start` and `window_end` bounds aligned with the Wednesday/Sunday scraper schedule. For 1-click Showcase Routes, `/api/routes/search/` automatically resolves available dates and selects the earliest active date in a single HTTP round-trip. If no itineraries exist on a requested date, the backend scans across a 4-day sliding window and automatically advances to the next available date.

---

### 📉 System Design: Free-Tier Sustainability & Look-to-Book Governance

Operating a live flight aggregator out-of-pocket requires strict pipeline governance. In flight aggregation, providers enforce **Look-to-Book (Search-to-Book) ratios** (standard industry baseline of 1,500:1) to prevent non-converting automated traffic from overwhelming airline reservation systems. 

Under Duffel's pricing model, accounts with zero monthly bookings are treated as having 1 order, granting a **baseline allowance of 1,500 free searches per month**. Searches beyond this quota incur an **Excess Search Fee of $0.005 per call**.

Querying a naive, brute-force Cartesian matrix across all Caribbean destinations and international gateways would rapidly blow past this quota. To ensure the application operates at **$0.00 actual cost** while preserving a large safety margin, the ETL pipeline utilizes a **Domain-Driven Waterfall Discovery Strategy**:

- **The Global Constraint Map:** Queries strictly model real-world aviation corridors across 7 Gateways and 8 Regional Hubs:
  - **North America:** `NYC` (transits `JFK`/`EWR`), `MIA` (direct American Airlines to `DOM`, and feeders `SJU`, `SXM`, `SKB`, `BGI`, `FDF`, `PTP`), and `CLT` (American Airlines hub feeding `ANU`, `BGI`, `UVF`, `SJU`, `SXM`, `SKB`).
  - **Europe:** `LON` (feeds Commonwealth hubs `ANU`, `BGI`, `SKB`), `PAR` (feeds French ferry ports `PTP`, `FDF`), `AMS` (direct KLM to `SXM`), and `FRA` (direct Condor to `BGI`).
  - **Direct Non-Stops to `DOM`:** Discovers direct non-stop trunks (`MIA <-> DOM` on American Airlines daily/multi-weekly and `EWR <-> DOM` on United Airlines Wednesdays & Saturdays) and active island turboprop/jet feeders (`ANU`, `BGI`, `SXM`, `SJU`, `SKB`). *Note: `EIS <-> DOM` is operated by interCaribbean Airways which is not integrated into Duffel NDC, so it is pruned from live scraping.*
- **Ferry Hand-Offs:** The pipeline cross-references maritime data from *L'Express des Îles* (`PTP`, `FDF`, `UVF` / Castries $\leftrightarrow$ Roseau `DMROS`), suppressing air queries for routes where sea transport is the dominant default.
- **Bi-Weekly 7-Day Rolling Schedule:**
  - **Wednesday Run:** Scrapes 4 days ahead (**Thursday, Friday, Saturday, Sunday**).
  - **Sunday Run:** Scrapes 3 days ahead (**Monday, Tuesday, Wednesday**).
  - **Full-Week Coverage:** Tiling the week across two coordinated runs ensures 100% coverage of all 7 days, capturing both weekday-specific island hoppers (such as Winair's Friday nonstops, United's Wed/Sat nonstops) and weekend services.

```mermaid
flowchart TD
    subgraph Gateways["International Gateways"]
        NYC["NYC (JFK/EWR)"]
        MIA["MIA (Miami)"]
        CLT["CLT (Charlotte)"]
        LON["LON (London)"]
        PAR["PAR (Paris)"]
        AMS["AMS (Amsterdam)"]
        FRA["FRA (Frankfurt)"]
    end

    subgraph Hubs["Caribbean Flight Hubs"]
        ANU["ANU (Antigua)"]
        BGI["BGI (Barbados)"]
        SXM["SXM (St. Maarten)"]
        SJU["SJU (San Juan)"]
        SKB["SKB (St. Kitts)"]
    end

    subgraph Ferries["Ferry Terminals (L'Express des Îles)"]
        PTP["PTP (Guadeloupe)"]
        FDF["FDF (Martinique)"]
        UVF["UVF (St. Lucia)"]
    end

    subgraph Target["Dominica"]
        DOM["DOM / DMROS (Dominica)"]
    end

    MIA ==> DOM
    NYC -. "Wed/Sat (EWR)" .-> DOM
    MIA --> SJU & SXM & SKB & BGI & PTP & FDF
    NYC --> ANU & BGI & UVF & SJU & SXM & SKB
    CLT --> ANU & BGI & UVF & SJU & SXM & SKB
    LON --> ANU & BGI & SKB
    PAR --> PTP & FDF
    AMS --> SXM
    FRA --> BGI

    ANU & BGI & SXM & SJU & SKB --> DOM
    PTP & FDF & UVF -. "Ferry" .-> DOM
```

**The Math (Why Bi-Weekly Wed/Sun?):**
By syncing the pipeline to a **bi-weekly cadence (4 days on Wednesday, 3 days on Sunday)**, the pipeline achieves complete weekly coverage within quota:

- **Wednesday:** 4 forecast days (3 standard days $\times$ 42 queries + Saturday $\times$ 44 queries including `EWR <-> DOM`) = **170 calls**
- **Sunday:** 3 forecast days (2 standard days $\times$ 42 queries + Wednesday $\times$ 44 queries including `EWR <-> DOM`) = **128 calls**
- **Weekly Total:** **298 calls / week** ($\approx$ **1,291 calls / month**)
- **Quota Consumption:** Uses **~86%** of Duffel's 1,500 free monthly search allowance.
- **Safety Margin:** Leaves ~209 free searches per month as an operational buffer for local testing, container restarts, and manual `run_scheduler --once` runs.
- **Total Incurred Cost:** **$0.00** (zero excess search fees).
- **Execution Time:** **$\approx 85$ seconds** on the Raspberry Pi (`prop-ferry-scheduler` container).

**Risk vs. Reward:** This tradeoff restricts a user's ability to plan vacations weeks in advance. However, the architectural reward is immense: it ensures a 100% live, self-healing database that seamlessly feeds the backend Stitcher (graph traversal) algorithm, proving the core routing logic operates flawlessly under enterprise constraints.

### Raspberry Pi Hardware Protection & Database Provisioning

To protect the host SD card from I/O degradation and database bloat:

- The PostgreSQL instance resides on a dedicated, isolated `database` Docker network preventing any external ingress. Database catalogs and user roles are dynamically provisioned via automated initialization scripts to completely segregate Prop & Ferry's data layer from other homelab applications.
- The ferry scraper executes within an `atomic` database transaction once scraping succeeds (non-empty results), cleanly wiping and replacing upcoming sailings without locking the UI or clearing data on upstream errors.
- `fetch_duffel_routes` actively prunes historical (past-date) flight instances on initialization (`date < today`) to keep PostgreSQL queries fast.

---

### 🔄 Architecture Shift: The Amadeus Deprecation

In its original iteration, this project relied on the **Amadeus Self-Service API** and its official Python SDK. However, Amadeus has been formally deprecated from this architecture in favor of the **Duffel REST API**.

This migration was executed for three critical engineering reasons:

1. **Discontinued Developer Support:** The Amadeus Python SDK and Self-Service developer portals suffer from a lack of modern support, frequent undocumented endpoint changes, and an overall degraded developer experience.
2. **SDK Dependency Risk:** Rather than relying on an abandoned or poorly maintained third-party SDK, the new Duffel integration utilizes standard Python `requests`. This removes a fragile dependency from the project and ensures the ETL pipeline communicates directly with the modern REST endpoints.
3. **Distribution Networks:** Amadeus's free tier aggressively sandboxes real-world data and frequently fails to capture major US carriers (like American Airlines). Duffel's Direct Connect (NDC) integration and Hahn Air partnerships natively surface the exact flights required to make Caribbean island-hopping functional.

_Note: The original Amadeus scraper (`fetch_routes.py`) has been removed from the active codebase and preserved in Git history to keep the repository lean._

---

## ⚙️ CI/CD & Monitoring

> [!NOTE]
> **CI/CD Evolution:** This project is deployed using a decentralized **GitHub Actions** edge runner, having migrated from a legacy Jenkins/JVM monolith to optimize compute overhead and security. 
> The legacy Groovy pipelines have been preserved for historical context in the [`archive/jenkins-pipeline`](https://github.com/rajivghandi767/prop-and-ferry/tree/archive/jenkins-pipeline) branch.

Automated GitHub Actions pipelines handle the full lifecycle of the application:
- **Event-Driven Deployment:** Commits to `main` trigger the full `Test Suite` (`python manage.py test`, `mypy .`, `Dockerfile.prod` + `gunicorn --check-config`, `npm ci`, `eslint`, `tsc -b && vite build`, and `vitest`), build multi-stage Docker images on `ubuntu-24.04-arm`, and immediately deploy to the Raspberry Pi via host-serialized (`flock`) rolling restarts (`docker compose up -d --wait`) with automatic healthcheck rollback. HashiCorp Vault is dynamically queried to inject runtime secrets.
- **Observability Stack:** Prometheus scrapes metrics across the containers, alerting Discord via Alertmanager if memory limits or service drops are detected.

ETL pipelines run inside the containerized `prop-ferry-scheduler` service (`python manage.py run_scheduler`) at **`02:30 AM` (`America/New_York`) every Wednesday & Sunday**, executing sequentially within the production Docker stack and posting ✅ success / 🚨 failure alerts directly to `#data-pipeline` (`DISCORD_DATAPIPES_WEBHOOK_URL`):
- **Flights (`fetch_duffel_routes`):** Populates the 3–4 day rolling Duffel flight window.
- **Alerting (`notify_unenriched`):** Scans for unknown airport or carrier stubs discovered by Duffel and posts enrichment alerts to `#data-pipeline`.
- **Ferries (`scrape_ferries`):** Scrapes and normalizes FRS Express / L'Express des Îles ferry schedules right after the flight window completes.

---

## 💻 Local Development

This section details how to replicate this environment locally. Everything is fully plug-and-play for local development without the need to manually modify `docker-compose.yml` configurations or environment paths.

> ⚠️ **Architecture Note:** To ensure strict parity with the production environment and eliminate local dependency issues, this project is exclusively containerized. Please ensure you have Docker installed before proceeding.

### Prerequisites

- 🐳 Docker & Docker Compose

### Getting Started

Local `docker-compose.yml` and `Dockerfile` configurations are already set to build directly from the source code folder for local development rather than pulling registry images. The `docker-compose.yml` is hardcoded to use `.env.example`, so absolutely no environment configuration is required.

**Spin up the stack:**
```bash
docker compose up -d --build
```
*Note: The database migrations and seed data scripts are automatically executed during container startup, securely bypassing any API restrictions!*

**Accessing Local Services:**
- Frontend: `http://localhost:5173`
- Backend API: `http://localhost:8000`

---

## 📬 Let's Connect

**Rajiv Wallace**  
*Self-taught Software Engineer based in NYC (originally from Dominica 🇩🇲). Aviation nerd, Formula One fan, Chelsea FC supporter, and passionate about robust Backend Development and bare-metal DevOps.*

[![LinkedIn](https://img.shields.io/badge/LinkedIn-0A66C2?style=flat-square&logo=linkedin&logoColor=white)](https://www.linkedin.com/in/rajiv-wallace)
[![Email](https://img.shields.io/badge/Email-EA4335?style=flat-square&logo=gmail&logoColor=white)](mailto:dev@rajivwallace.com)
[![Portfolio](https://img.shields.io/badge/Portfolio-000000?style=flat-square&logo=dev.to&logoColor=white)](https://rajivwallace.com)
