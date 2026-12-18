-- Flight data warehouse: schema.
-- Tables are created only if they do not exist, so running this file again is safe.
-- Note: SQLite checks foreign keys only when "PRAGMA foreign_keys = ON" is set
-- on the connection (fdw/db.py does that).

-- One row per imported flight (one telemetry file = one flight).
CREATE TABLE IF NOT EXISTS flights (
    id           INTEGER PRIMARY KEY,
    label        TEXT,
    source_file  TEXT NOT NULL,
    file_sha256  TEXT NOT NULL UNIQUE,                  -- the same file cannot be imported twice
    imported_at  TEXT NOT NULL DEFAULT (datetime('now')),
    started_at   REAL,                                  -- unix time of the first sample
    ended_at     REAL                                   -- unix time of the last sample
);

-- One row per telemetry sample.
CREATE TABLE IF NOT EXISTS telemetry (
    id           INTEGER PRIMARY KEY,
    flight_id    INTEGER NOT NULL REFERENCES flights(id) ON DELETE CASCADE,
    seq          INTEGER NOT NULL CHECK (seq >= 0),
    ts           REAL    NOT NULL,                      -- time the sample was taken (unix seconds)
    recv_time    REAL    NOT NULL,
    latency_ms   REAL    NOT NULL CHECK (latency_ms >= 0),
    altitude_m   REAL    NOT NULL,
    speed_ms     REAL    NOT NULL CHECK (speed_ms >= 0),
    accel_ms2    REAL    NOT NULL,
    battery_pct  REAL    NOT NULL CHECK (battery_pct BETWEEN 0 AND 100),
    lat          REAL    NOT NULL CHECK (lat BETWEEN -90 AND 90),
    lon          REAL    NOT NULL CHECK (lon BETWEEN -180 AND 180),
    heading_deg  REAL    NOT NULL CHECK (heading_deg BETWEEN 0 AND 360)
);

-- Almost every query filters by flight and orders or filters by time.
CREATE INDEX IF NOT EXISTS idx_telemetry_flight_ts ON telemetry (flight_id, ts);

-- Alarm state changes (RAISED / CLEARED) recorded by the ground station.
CREATE TABLE IF NOT EXISTS alarm_events (
    id         INTEGER PRIMARY KEY,
    flight_id  INTEGER NOT NULL REFERENCES flights(id) ON DELETE CASCADE,
    ts         REAL    NOT NULL,
    severity   TEXT    NOT NULL CHECK (severity IN ('WARNING', 'CRITICAL')),
    name       TEXT    NOT NULL,
    state      TEXT    NOT NULL CHECK (state IN ('RAISED', 'CLEARED')),
    message    TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_alarm_flight_ts ON alarm_events (flight_id, ts);

-- Limits used by the violation view. The CHECK (id = 1) keeps this a single-row table.
CREATE TABLE IF NOT EXISTS limits (
    id                   INTEGER PRIMARY KEY CHECK (id = 1),
    altitude_max_m       REAL NOT NULL,
    altitude_min_m       REAL NOT NULL,
    speed_max_ms         REAL NOT NULL,
    battery_warning_pct  REAL NOT NULL
);

INSERT OR IGNORE INTO limits (id, altitude_max_m, altitude_min_m, speed_max_ms, battery_warning_pct)
VALUES (1, 140.0, 95.0, 24.5, 20.0);
