"""Imports ground station CSV logs into the database.

Rules:
  * a line that cannot be parsed (missing field, not a number) is skipped and counted
  * a value that breaks a database rule (battery above 100 %, latitude 123 ...) aborts
    the whole import. Everything is done in ONE transaction, so nothing is left half-imported
  * the same file cannot be imported twice (its SHA-256 hash is unique)
"""
from __future__ import annotations

import csv
import hashlib
import math
import sqlite3
from dataclasses import dataclass
from pathlib import Path

TELEMETRY_COLUMNS = ("recv_time", "latency_ms", "seq", "timestamp", "altitude_m", "speed_ms",
                     "accel_ms2", "battery_pct", "lat", "lon", "heading_deg")
ALARM_COLUMNS = ("time", "severity", "name", "state", "message")


class FlightImportError(Exception):
    """The file could not be imported."""


class DuplicateFlightError(FlightImportError):
    """This exact file has already been imported."""


@dataclass
class ImportResult:
    flight_id: int
    label: str | None
    samples: int
    alarms: int
    skipped_lines: int


def _number(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("not a finite number")
    return number


def _parse_telemetry(row: dict) -> tuple:
    """Return the values in the order of the telemetry table (after flight_id)."""
    return (
        int(row["seq"]), _number(row["timestamp"]), _number(row["recv_time"]),
        _number(row["latency_ms"]), _number(row["altitude_m"]), _number(row["speed_ms"]),
        _number(row["accel_ms2"]), _number(row["battery_pct"]), _number(row["lat"]),
        _number(row["lon"]), _number(row["heading_deg"]),
    )


def _parse_alarm(row: dict) -> tuple:
    for column in ("severity", "name", "state", "message"):
        if row[column] is None:
            raise ValueError("missing field")
    return (_number(row["time"]), row["severity"].strip(), row["name"].strip(),
            row["state"].strip(), row["message"])


def _read_rows(path: Path, required: tuple, parse) -> tuple[list[tuple], int]:
    rows: list[tuple] = []
    skipped = 0
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise FlightImportError(f"The file is empty: {path}")
        missing = [c for c in required if c not in reader.fieldnames]
        if missing:
            raise FlightImportError(f"Missing column(s) {missing} in {path}. Is this the right kind of log?")
        for row in reader:
            try:
                rows.append(parse(row))
            except (ValueError, TypeError, KeyError):
                skipped += 1
    return rows, skipped


def import_flight(conn: sqlite3.Connection, telemetry_path, alarms_path=None, label=None) -> ImportResult:
    telemetry_path = Path(telemetry_path)
    digest = hashlib.sha256(telemetry_path.read_bytes()).hexdigest()

    samples, skipped = _read_rows(telemetry_path, TELEMETRY_COLUMNS, _parse_telemetry)
    if not samples:
        raise FlightImportError(f"No valid telemetry rows in {telemetry_path}")
    alarms: list[tuple] = []
    if alarms_path is not None:
        alarms, skipped_alarms = _read_rows(Path(alarms_path), ALARM_COLUMNS, _parse_alarm)
        skipped += skipped_alarms

    try:
        with conn:   # one transaction: commit if everything works, rollback on any error
            cursor = conn.execute(
                "INSERT INTO flights (label, source_file, file_sha256) VALUES (?, ?, ?)",
                (label, telemetry_path.name, digest))
            flight_id = cursor.lastrowid
            conn.executemany(
                "INSERT INTO telemetry (flight_id, seq, ts, recv_time, latency_ms, altitude_m, speed_ms,"
                " accel_ms2, battery_pct, lat, lon, heading_deg) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                ((flight_id, *s) for s in samples))
            conn.executemany(
                "INSERT INTO alarm_events (flight_id, ts, severity, name, state, message) VALUES (?,?,?,?,?,?)",
                ((flight_id, *a) for a in alarms))
            conn.execute(
                "UPDATE flights SET started_at = (SELECT MIN(ts) FROM telemetry WHERE flight_id = ?),"
                " ended_at = (SELECT MAX(ts) FROM telemetry WHERE flight_id = ?) WHERE id = ?",
                (flight_id, flight_id, flight_id))
    except sqlite3.IntegrityError as error:
        if "file_sha256" in str(error):
            raise DuplicateFlightError(f"{telemetry_path.name} was already imported") from error
        raise FlightImportError(
            f"{telemetry_path.name} breaks a database rule, nothing was imported: {error}") from error

    return ImportResult(flight_id, label, len(samples), len(alarms), skipped)


def import_directory(conn: sqlite3.Connection, directory) -> tuple[list[ImportResult], list[str]]:
    """Import every <name>_telemetry.csv (with <name>_alarms.csv if present).

    Returns (imported flights, messages about files that were skipped).
    """
    results: list[ImportResult] = []
    messages: list[str] = []
    for telemetry in sorted(Path(directory).glob("*_telemetry.csv")):
        name = telemetry.name[: -len("_telemetry.csv")]
        alarms = telemetry.with_name(f"{name}_alarms.csv")
        try:
            results.append(import_flight(conn, telemetry, alarms if alarms.exists() else None, label=name))
        except DuplicateFlightError:
            messages.append(f"{telemetry.name}: already imported, skipped")
        except FlightImportError as error:
            messages.append(f"{telemetry.name}: {error}")
    return results, messages
