"""Shows what an index does: same query, with and without idx_telemetry_flight_ts."""
from __future__ import annotations

import random
import time

from .db import connect, init_schema

QUERY = ("SELECT AVG(altitude_m) FROM telemetry "
         "WHERE flight_id = ? AND ts BETWEEN ? AND ?")


def build_database(flights: int, samples_per_flight: int):
    """An in-memory database full of synthetic flights."""
    conn = connect(":memory:")
    init_schema(conn)
    rng = random.Random(7)
    with conn:
        for flight in range(1, flights + 1):
            conn.execute("INSERT INTO flights (id, label, source_file, file_sha256) VALUES (?, ?, ?, ?)",
                         (flight, f"synthetic_{flight}", "synthetic", f"hash-{flight}"))
            conn.executemany(
                "INSERT INTO telemetry (flight_id, seq, ts, recv_time, latency_ms, altitude_m, speed_ms,"
                " accel_ms2, battery_pct, lat, lon, heading_deg) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                ((flight, i, 1000.0 + i * 0.1, 1000.0 + i * 0.1, 0.3, 100 + rng.random() * 40,
                  22.0, 0.0, 90.0, 40.9, 29.2, 90.0) for i in range(samples_per_flight)))
    return conn


def query_plan(conn, params, tag: str = "") -> str:
    # The tag changes the SQL text on purpose. A statement that was already prepared is
    # kept in a cache, and its plan would not reflect an index that was added or dropped later.
    rows = conn.execute(f"EXPLAIN QUERY PLAN /* {tag} */ " + QUERY, params).fetchall()
    return "; ".join(row["detail"] for row in rows)


def time_query(conn, params, repeats: int) -> float:
    start = time.perf_counter()
    for _ in range(repeats):
        conn.execute(QUERY, params).fetchone()
    return time.perf_counter() - start


def run(flights: int = 40, samples_per_flight: int = 5000, repeats: int = 200) -> dict:
    conn = build_database(flights, samples_per_flight)
    target = flights // 2
    params = (target, 1000.0 + 100.0, 1000.0 + 160.0)

    with_index = {"plan": query_plan(conn, params, "with index"), "seconds": time_query(conn, params, repeats)}
    conn.execute("DROP INDEX idx_telemetry_flight_ts")
    without_index = {"plan": query_plan(conn, params, "without index"), "seconds": time_query(conn, params, repeats)}
    conn.close()
    return {"rows": flights * samples_per_flight, "repeats": repeats,
            "with_index": with_index, "without_index": without_index}
