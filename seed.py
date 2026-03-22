"""
Seed script — populates DispatchIQ with a small Deliveroo-style scenario.
5 riders + 6 orders spread across central London.

Usage:
    python seed.py
"""

import urllib.request
import urllib.error
import json
import datetime

BASE = "http://localhost:8000"


def post(path: str, body: dict) -> dict:
    data = json.dumps(body).encode()
    req = urllib.request.Request(
        f"{BASE}{path}",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read())


NOW = datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")

# ── Riders (available, scattered across central London) ─────────────────────
RIDERS = [
    {"rider_id": "11111111-0000-0000-0000-000000000001", "latitude": 51.5130, "longitude": -0.1270, "heading": 0.0,   "speed": 4.5},  # Soho
    {"rider_id": "11111111-0000-0000-0000-000000000002", "latitude": 51.5074, "longitude": -0.1278, "heading": 90.0,  "speed": 6.0},  # Covent Garden
    {"rider_id": "11111111-0000-0000-0000-000000000003", "latitude": 51.5155, "longitude": -0.1419, "heading": 180.0, "speed": 3.8},  # Fitzrovia
    {"rider_id": "11111111-0000-0000-0000-000000000004", "latitude": 51.5005, "longitude": -0.1245, "heading": 270.0, "speed": 5.1},  # Waterloo
    {"rider_id": "11111111-0000-0000-0000-000000000005", "latitude": 51.5200, "longitude": -0.1350, "heading": 45.0,  "speed": 7.2},  # Bloomsbury
]

# ── Orders (pickup near restaurants, dropoff at customers) ───────────────────
ORDERS = [
    {   # Nando's Soho → customer in Covent Garden
        "customer_id": "cust_001",
        "pickup_lat": 51.5130, "pickup_lon": -0.1270,
        "dropoff_lat": 51.5117, "dropoff_lon": -0.1240,
        "priority": "normal",
    },
    {   # Shake Shack Covent Garden → customer near Strand
        "customer_id": "cust_002",
        "pickup_lat": 51.5113, "pickup_lon": -0.1237,
        "dropoff_lat": 51.5094, "dropoff_lon": -0.1197,
        "priority": "high",
    },
    {   # Dishoom King's Cross → customer in Fitzrovia
        "customer_id": "cust_003",
        "pickup_lat": 51.5301, "pickup_lon": -0.1237,
        "dropoff_lat": 51.5155, "dropoff_lon": -0.1400,
        "priority": "urgent",
    },
    {   # Wahaca Waterloo → customer in Southwark
        "customer_id": "cust_004",
        "pickup_lat": 51.5040, "pickup_lon": -0.1132,
        "dropoff_lat": 51.5020, "dropoff_lon": -0.1060,
        "priority": "normal",
    },
    {   # Itsu Soho → customer in Oxford Circus
        "customer_id": "cust_005",
        "pickup_lat": 51.5125, "pickup_lon": -0.1320,
        "dropoff_lat": 51.5152, "dropoff_lon": -0.1415,
        "priority": "low",
    },
    {   # Burger King Bloomsbury → customer near Russell Square
        "customer_id": "cust_006",
        "pickup_lat": 51.5210, "pickup_lon": -0.1270,
        "dropoff_lat": 51.5230, "dropoff_lon": -0.1220,
        "priority": "high",
    },
]


def main():
    print("Seeding riders...")
    for r in RIDERS:
        try:
            resp = post("/api/v1/riders/location", {**r, "timestamp": NOW})
            print(f"  Rider {r['rider_id'][-4:]} → geohash {resp.get('current_geohash')} ({resp.get('status')})")
        except urllib.error.HTTPError as e:
            print(f"  ERROR rider {r['rider_id'][-4:]}: {e.read().decode()}")

    print("\nSeeding orders...")
    for o in ORDERS:
        try:
            resp = post("/api/v1/orders", o)
            print(f"  Order {resp.get('id', '')[:8]}… {o['customer_id']} [{o['priority']}] → geohash {resp.get('pickup_geohash')}")
        except urllib.error.HTTPError as e:
            print(f"  ERROR order {o['customer_id']}: {e.read().decode()}")

    print("\nDone. Refresh http://localhost:5173 to see the dashboard update.")


if __name__ == "__main__":
    main()
