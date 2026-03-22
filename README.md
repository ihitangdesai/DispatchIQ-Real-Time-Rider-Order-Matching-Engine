# DispatchIQ — Real-Time Rider-Order Matching Engine

> A production-grade, real-time dispatch platform built with FastAPI, Redis, PostGIS, and React.
> Features geohash-partitioned zone queues, Hungarian algorithm batch matching, and a live WebSocket telemetry dashboard.

**Author:** Hitang Desai

---

## Table of Contents

- [Overview](#overview)
- [Architecture](#architecture)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [Getting Started](#getting-started)
- [API Reference](#api-reference)
- [WebSocket Telemetry](#websocket-telemetry)
- [Dashboard](#dashboard)
- [Configuration](#configuration)
- [Running Tests](#running-tests)
- [Design Decisions](#design-decisions)

---

## Overview

DispatchIQ solves the real-time rider-order matching problem at scale. Orders arrive continuously, riders broadcast their location at ~1 Hz, and the engine must assign batches of co-located orders to the nearest available riders in near-real-time.

The system is split into three phases:

| Phase | Description | Status |
|-------|-------------|--------|
| 1 | Ingestion & Geohashing — order/rider intake, PostGIS persistence | ✅ Complete |
| 2 | Dispatch Engine — greedy spatial batching + Hungarian algorithm matching | ✅ Complete |
| 3 | Telemetry & WebSocket Dashboard — live P95 latency, queue depth, zone saturation | ✅ Complete |

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                        React Dashboard                          │
│   useTelemetryStream (WebSocket + exponential backoff)          │
│   LatencyHistogram (Recharts)  │  ZoneSaturationGrid            │
└────────────────────────┬────────────────────────────────────────┘
                         │  ws://host/ws/telemetry (JSON @ 500ms)
┌────────────────────────▼────────────────────────────────────────┐
│                    FastAPI Backend                               │
│                                                                 │
│  POST /api/v1/orders          POST /api/v1/riders/location      │
│         │                              │                        │
│         ▼                              ▼                        │
│    asyncpg pool ──────────────── PostgreSQL + PostGIS           │
│         │                              │                        │
│         ▼                              ▼                        │
│    Redis zone queues ◄──────── Redis rider indexes              │
│    dispatch:orders:{geohash}   dispatch:riders:{geohash}        │
│         │                                                       │
│         ▼                                                       │
│    DispatchWorker (50ms poll)                                   │
│    ├── Greedy spatial batching (Haversine)                      │
│    ├── Hungarian algorithm (scipy) via ProcessPoolExecutor      │
│    └── DB persistence (UPDATE orders + riders)                  │
│                                                                 │
│    TelemetryCollector ──► WebSocketManager ──► dashboard        │
│    (pipelined Redis SCAN)   (asyncio.Task)    (broadcast)       │
└─────────────────────────────────────────────────────────────────┘
```

### Key Design Choices

- **Geohash partitioning** — orders and riders are bucketed into `~153m × 153m` cells (precision 7). The dispatch worker polls per-zone, enabling horizontal scaling by zone.
- **Greedy nearest-neighbour batching** — co-located orders within 800m are clustered before matching, reducing the size of the assignment problem.
- **Hungarian algorithm** — globally optimal batch↔rider assignment via `scipy.optimize.linear_sum_assignment`, offloaded to a `ProcessPoolExecutor` so it never blocks the async event loop.
- **Pipelined Redis** — zone discovery, queue drain, and rider lookup are all batched into single Redis pipeline round-trips.
- **Throttled WebSocket updates** — the React hook caps state updates at 2 Hz regardless of server broadcast frequency, preventing re-render storms.

---

## Tech Stack

### Backend
| Library | Purpose |
|---|---|
| **FastAPI** | Async HTTP + WebSocket framework |
| **asyncpg** | High-performance async PostgreSQL driver |
| **PostGIS** | Spatial indexing for proximity queries |
| **redis-py (async)** | Zone queues, rider indexes, latency sorted sets |
| **NumPy + SciPy** | Vectorised Haversine distance matrix + Hungarian solver |
| **Pydantic v2** | Request/response validation, strict typing |
| **uvicorn** | ASGI server |

### Frontend
| Library | Purpose |
|---|---|
| **React 19** | UI framework |
| **TypeScript 5.9** | Strict type safety for WebSocket payloads |
| **Recharts** | P95 latency histogram |
| **Vite 8** | Dev server + production bundler |

### Infrastructure
| Service | Purpose |
|---|---|
| **PostgreSQL 16 + PostGIS 3.4** | Persistent order/rider storage with spatial indexes |
| **Redis 7** | Ephemeral dispatch state (queues, indexes, metrics) |
| **Docker Compose** | Local development stack orchestration |

---

## Project Structure

```
dispatchiq/
├── app/                        # FastAPI backend
│   ├── main.py                 # App factory + lifespan (startup/shutdown)
│   ├── config.py               # Pydantic settings (env-var driven)
│   ├── models.py               # All Pydantic models (requests, domain, telemetry)
│   ├── routes.py               # Ingestion endpoints (orders, rider location)
│   ├── database.py             # asyncpg pool lifecycle
│   ├── redis_state.py          # Redis zone queues + rider index manager
│   ├── geohash.py              # Pure-Python geohash encoder/decoder
│   ├── batching.py             # Greedy spatial clustering
│   ├── matcher.py              # Hungarian algorithm (ProcessPoolExecutor-safe)
│   ├── worker.py               # Async dispatch orchestrator (50ms poll loop)
│   ├── telemetry.py            # Redis metrics collector (P95, queue depth)
│   ├── ws_manager.py           # WebSocket connection registry + broadcast loop
│   └── ws_routes.py            # /ws/telemetry endpoint
│
├── dashboard/                  # React + TypeScript frontend
│   └── src/
│       ├── App.tsx             # Main dashboard shell
│       ├── index.css           # Dark-theme design system
│       ├── types/
│       │   └── telemetry.ts    # TypeScript interfaces for WS payloads
│       ├── hooks/
│       │   └── useTelemetryStream.ts   # WebSocket hook (backoff + throttle)
│       └── components/
│           ├── LatencyHistogram.tsx    # Per-zone P95 bar chart
│           └── ZoneSaturationGrid.tsx  # Zone health grid
│
├── db/
│   └── schema.sql              # PostGIS DDL (zones, orders, riders + indexes)
│
├── tests/
│   ├── test_geohash.py
│   ├── test_batching.py
│   └── test_matcher.py
│
├── docker-compose.yml          # Full local stack
├── Dockerfile.api              # FastAPI container
├── pyproject.toml              # Python dependencies + tooling config
└── .env.example                # Environment variable template
```

---

## Getting Started

### Prerequisites

- Docker & Docker Compose
- Python 3.11+
- Node.js 22+ / npm

### Option A — Full Docker Stack

```bash
# Clone the repo
git clone https://github.com/hitangdesai/dispatchiq.git
cd dispatchiq

# Configure environment
cp .env.example .env

# Start everything
docker compose up
```

- Backend API: http://localhost:8000
- Dashboard: http://localhost:5173
- API docs: http://localhost:8000/docs

### Option B — Local Development (recommended)

**1. Start infrastructure**
```bash
docker compose up -d postgres redis
```

**2. Set up Python environment**
```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

pip install -e ".[dev]"

cp .env.example .env
```

**3. Start the backend**
```bash
uvicorn app.main:app --reload --port 8000
```

**4. Start the dashboard (separate terminal)**
```bash
cd dashboard
npm install
npm run dev
```

Open http://localhost:5173 — the dashboard connects automatically via WebSocket.

---

## API Reference

### `POST /api/v1/orders`

Create a new delivery order. The pickup geohash is computed automatically and the order is pushed into the Redis zone queue for dispatch.

**Request body:**
```json
{
  "customer_id": "cust_abc123",
  "pickup_lat": 51.5074,
  "pickup_lon": -0.1278,
  "dropoff_lat": 51.5155,
  "dropoff_lon": -0.1419,
  "priority": "normal"
}
```

**Priority values:** `low` · `normal` · `high` · `urgent`

**Response `201`:**
```json
{
  "id": "uuid",
  "customer_id": "cust_abc123",
  "status": "pending",
  "pickup_geohash": "gcpvhef",
  "dropoff_geohash": "gcpvhe3",
  "priority": "normal",
  "created_at": "2026-03-22T10:00:00Z"
}
```

---

### `POST /api/v1/riders/location`

Update a rider's current location at ~1 Hz. Upserts the rider record and registers them in the Redis zone index for the dispatch worker.

**Request body:**
```json
{
  "rider_id": "f47ac10b-58cc-4372-a567-0e02b2c3d479",
  "latitude": 51.5074,
  "longitude": -0.1278,
  "heading": 90.0,
  "speed": 5.2,
  "timestamp": "2026-03-22T10:00:00Z"
}
```

**Response `200`:**
```json
{
  "rider_id": "f47ac10b-...",
  "current_geohash": "gcpvhef",
  "status": "available",
  "updated_at": "2026-03-22T10:00:00Z"
}
```

---

### `GET /health`

```json
{
  "status": "healthy",
  "version": "0.3.0",
  "db_connected": true
}
```

Full interactive docs available at http://localhost:8000/docs.

---

## WebSocket Telemetry

Connect to `ws://localhost:8000/ws/telemetry` to receive a `TelemetrySnapshot` JSON frame every 500ms.

### Payload schema

```typescript
interface TelemetrySnapshot {
  timestamp: string;               // ISO-8601
  zones: ZoneTelemetry[];
  total_pending_orders: number;
  total_available_riders: number;
  total_assignments_last_60s: number;
}

interface ZoneTelemetry {
  zone: string;                    // geohash string
  queue_depth: number;             // pending orders in zone
  rider_count: number;             // available riders in zone
  p95_latency_ms: number;          // P95 dispatch cycle latency (last 60s)
  saturation_ratio: number;        // queue_depth / max(1, rider_count)
}
```

### Reconnection

The `useTelemetryStream` hook handles reconnection automatically with exponential backoff:

| Attempt | Delay |
|---------|-------|
| 1 | 500ms |
| 2 | 1s |
| 3 | 2s |
| 4 | 4s |
| … | … |
| 10+ | 30s (capped) |

---

## Dashboard

The React dashboard renders three views driven entirely by the WebSocket stream:

**Global stats bar**
- Total pending orders across all zones
- Total available riders across all zones
- Assignments completed in the last 60 seconds
- Number of active geohash zones

**P95 Latency Histogram** — Recharts bar chart, one bar per zone, color-coded:
- 🟢 Green — P95 < 50ms
- 🟡 Yellow — P95 < 150ms
- 🔴 Red — P95 ≥ 150ms

**Zone Saturation Grid** — sorted worst-first, each card shows queue depth, rider count, P95 latency, and saturation ratio with a health badge:
- **Healthy** — ratio ≤ 1.0
- **Moderate** — ratio ≤ 3.0
- **Elevated** — ratio ≤ 6.0
- **Critical** — ratio > 6.0

---

## Configuration

All settings are read from environment variables prefixed with `DISPATCH_`. Copy `.env.example` to `.env` to get started.

| Variable | Default | Description |
|---|---|---|
| `DISPATCH_DATABASE_URL` | `postgresql://dispatch:dispatch@localhost:5432/dispatchiq` | asyncpg connection string |
| `DISPATCH_REDIS_URL` | `redis://localhost:6379/0` | Redis connection string |
| `DISPATCH_GEOHASH_PRECISION` | `7` | Spatial partition cell size (~153m at precision 7) |
| `DISPATCH_POLL_INTERVAL_MS` | `50` | Dispatch worker polling cadence |
| `DISPATCH_BATCH_DISTANCE_THRESHOLD_M` | `800.0` | Max intra-batch pickup radius (metres) |
| `DISPATCH_MAX_BATCH_SIZE` | `5` | Max orders per delivery batch |
| `DISPATCH_WORKER_EXECUTOR_MAX_WORKERS` | `4` | ProcessPoolExecutor concurrency for matching |
| `DISPATCH_TELEMETRY_BROADCAST_INTERVAL_MS` | `500` | WebSocket push cadence |
| `VITE_WS_URL` | `ws://localhost:8000/ws/telemetry` | Dashboard WebSocket URL (frontend env var) |

---

## Running Tests

```bash
# Install dev dependencies
pip install -e ".[dev]"

# Run all tests
pytest

# Run with verbose output
pytest -v

# Run a specific module
pytest tests/test_matcher.py -v
```

Test coverage:

| Module | Tests |
|---|---|
| `test_geohash.py` | Encode/decode round-trips, neighbor calculation, known coordinates |
| `test_batching.py` | Haversine distance, greedy clustering, centroid accuracy, all-orders-assigned guarantee |
| `test_matcher.py` | Cost matrix shape, Hungarian solver correctness, optimal pairings |

---

## Design Decisions

**Why geohash over PostGIS ST_DWithin for dispatch partitioning?**
PostGIS proximity queries are excellent for one-off spatial lookups, but running `ST_DWithin` scans across thousands of rows on every 50ms dispatch cycle is expensive. Geohash keys let us use Redis as an O(1) zone lookup with no database roundtrip for the hot path. PostGIS is still used for durable storage and reporting queries.

**Why ProcessPoolExecutor for the Hungarian algorithm?**
`scipy.optimize.linear_sum_assignment` is a CPU-bound C extension. Running it directly in an async function would block the entire event loop. The executor serialises inputs as plain dicts (pickle-safe), solves in a separate process, and returns results without touching the event loop.

**Why not use Redis Streams for order ingestion?**
Redis Lists with `LRANGE + LTRIM` pipelining gives us atomic batch draining in a single round-trip, which is sufficient for the 50ms poll cadence. Streams would add consumer group complexity without a meaningful benefit at this scale.

**Why throttle WebSocket state updates in React?**
The server broadcasts at 500ms but network jitter can cause bursts. Without throttling, React would re-render the entire histogram and grid on every message. The `useRef`-based trailing throttle ensures state updates are at most 2 Hz regardless of message rate.

---

## License

MIT

---

*Built by **Hitang Desai***
