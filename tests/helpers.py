"""Shared helpers for the tests."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fdw.db import connect, init_schema  # noqa: E402

T0 = 1000.0


def new_db():
    conn = connect(":memory:")
    init_schema(conn)
    return conn


def sample(seq, t, alt=100.0, speed=20.0, battery=90.0, lat=40.9, lon=29.2, latency=0.5):
    return dict(seq=seq, ts=T0 + t, recv_time=T0 + t, latency_ms=latency, altitude_m=alt,
                speed_ms=speed, accel_ms2=0.0, battery_pct=battery, lat=lat, lon=lon, heading_deg=90.0)


def add_flight(conn, samples, label="test", flight_id=None):
    """Insert a flight and its samples (a list of dicts made with sample())."""
    cursor = conn.execute(
        "INSERT INTO flights (id, label, source_file, file_sha256) VALUES (?, ?, ?, ?)",
        (flight_id, label, "test.csv", f"hash-{label}-{len(samples)}-{flight_id}"))
    fid = cursor.lastrowid
    conn.executemany(
        "INSERT INTO telemetry (flight_id, seq, ts, recv_time, latency_ms, altitude_m, speed_ms, accel_ms2,"
        " battery_pct, lat, lon, heading_deg) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        [(fid, s["seq"], s["ts"], s["recv_time"], s["latency_ms"], s["altitude_m"], s["speed_ms"],
          s["accel_ms2"], s["battery_pct"], s["lat"], s["lon"], s["heading_deg"]) for s in samples])
    conn.execute("UPDATE flights SET started_at = (SELECT MIN(ts) FROM telemetry WHERE flight_id = ?),"
                 " ended_at = (SELECT MAX(ts) FROM telemetry WHERE flight_id = ?) WHERE id = ?",
                 (fid, fid, fid))
    conn.commit()
    return fid


def summary(conn, flight_id):
    return conn.execute("SELECT * FROM v_flight_summary WHERE flight_id = ?", (flight_id,)).fetchone()
