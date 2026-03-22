-- ============================================================================
-- DispatchIQ — PostGIS Foundation Schema
-- Optimized DDL for riders, orders, and dispatch zones.
-- Requires PostgreSQL 15+ with PostGIS 3.x extension.
-- ============================================================================

-- Enable required extensions
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pgcrypto;   -- for gen_random_uuid()

-- ============================================================================
-- ENUM types for constrained status fields
-- ============================================================================
DO $$ BEGIN
    CREATE TYPE rider_status AS ENUM ('available', 'busy', 'offline');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE order_status AS ENUM (
        'pending',        -- awaiting dispatch
        'assigned',       -- matched to a rider
        'picked_up',      -- rider has collected the order
        'delivered',      -- completed
        'cancelled'       -- cancelled by customer or system
    );
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE order_priority AS ENUM ('low', 'normal', 'high', 'urgent');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

-- ============================================================================
-- 1. ZONES — Geohash-based dispatch partitions
-- ============================================================================
CREATE TABLE IF NOT EXISTS zones (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    geohash_code    VARCHAR(12) NOT NULL UNIQUE,
    precision_level SMALLINT    NOT NULL DEFAULT 6,
    bounds          GEOMETRY(Polygon, 4326),
    is_active       BOOLEAN     NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Spatial index on zone bounding polygons for ST_Within / ST_Intersects
CREATE INDEX IF NOT EXISTS idx_zones_bounds_gist
    ON zones USING GiST (bounds);

-- Fast lookup by geohash prefix
CREATE INDEX IF NOT EXISTS idx_zones_geohash_code
    ON zones (geohash_code varchar_pattern_ops);

-- ============================================================================
-- 2. RIDERS — Courier profiles with live location
-- ============================================================================
CREATE TABLE IF NOT EXISTS riders (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name            VARCHAR(255) NOT NULL,
    status          rider_status NOT NULL DEFAULT 'offline',
    current_location GEOMETRY(Point, 4326),
    current_geohash VARCHAR(12),
    heading_deg     DOUBLE PRECISION,           -- travel direction (0-360)
    speed_mps       DOUBLE PRECISION,           -- metres per second
    last_seen_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- *** GiST spatial index — the critical index for nearest-rider queries ***
CREATE INDEX IF NOT EXISTS idx_riders_location_gist
    ON riders USING GiST (current_location);

-- B-tree for status filtering (e.g. WHERE status = 'available')
CREATE INDEX IF NOT EXISTS idx_riders_status
    ON riders (status);

-- B-tree for geohash zone partitioning lookups
CREATE INDEX IF NOT EXISTS idx_riders_geohash
    ON riders (current_geohash);

-- Composite: available riders within a geohash zone (hot query path)
CREATE INDEX IF NOT EXISTS idx_riders_geohash_status
    ON riders (current_geohash, status)
    WHERE status = 'available';

-- ============================================================================
-- 3. ORDERS — Pickup / dropoff with spatial columns
-- ============================================================================
CREATE TABLE IF NOT EXISTS orders (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_id       VARCHAR(255) NOT NULL,
    status            order_status   NOT NULL DEFAULT 'pending',
    priority          order_priority NOT NULL DEFAULT 'normal',

    -- Pickup location
    pickup_location   GEOMETRY(Point, 4326) NOT NULL,
    pickup_geohash    VARCHAR(12) NOT NULL,

    -- Dropoff location
    dropoff_location  GEOMETRY(Point, 4326) NOT NULL,
    dropoff_geohash   VARCHAR(12) NOT NULL,

    -- Assignment tracking
    assigned_rider_id UUID REFERENCES riders(id),
    assigned_at       TIMESTAMPTZ,
    picked_up_at      TIMESTAMPTZ,
    delivered_at      TIMESTAMPTZ,

    -- Timestamps
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- *** GiST spatial indexes — lightning-fast proximity queries ***
CREATE INDEX IF NOT EXISTS idx_orders_pickup_gist
    ON orders USING GiST (pickup_location);

CREATE INDEX IF NOT EXISTS idx_orders_dropoff_gist
    ON orders USING GiST (dropoff_location);

-- B-tree on status for dispatch queue queries
CREATE INDEX IF NOT EXISTS idx_orders_status
    ON orders (status);

-- B-tree on pickup geohash for zone-partitioned dispatch
CREATE INDEX IF NOT EXISTS idx_orders_pickup_geohash
    ON orders (pickup_geohash);

-- Composite: pending orders in a geohash zone (dispatch hot path)
CREATE INDEX IF NOT EXISTS idx_orders_geohash_status
    ON orders (pickup_geohash, status)
    WHERE status = 'pending';

-- Composite: orders assigned to a specific rider
CREATE INDEX IF NOT EXISTS idx_orders_assigned_rider
    ON orders (assigned_rider_id)
    WHERE assigned_rider_id IS NOT NULL;

-- ============================================================================
-- Auto-update `updated_at` trigger
-- ============================================================================
CREATE OR REPLACE FUNCTION trigger_set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Apply trigger to all tables
DO $$ BEGIN
    CREATE TRIGGER set_riders_updated_at
        BEFORE UPDATE ON riders
        FOR EACH ROW EXECUTE FUNCTION trigger_set_updated_at();
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TRIGGER set_orders_updated_at
        BEFORE UPDATE ON orders
        FOR EACH ROW EXECUTE FUNCTION trigger_set_updated_at();
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TRIGGER set_zones_updated_at
        BEFORE UPDATE ON zones
        FOR EACH ROW EXECUTE FUNCTION trigger_set_updated_at();
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;
