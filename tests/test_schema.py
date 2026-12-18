import sqlite3
import unittest

from helpers import add_flight, new_db, sample
from fdw.db import init_schema


class SchemaTests(unittest.TestCase):
    def setUp(self):
        self.conn = new_db()
        self.addCleanup(self.conn.close)
        self.flight = add_flight(self.conn, [sample(1, 0.0)])

    def insert_sample(self, **changes):
        values = dict(flight_id=self.flight, seq=2, ts=1001.0, recv_time=1001.0, latency_ms=0.5,
                      altitude_m=100.0, speed_ms=20.0, accel_ms2=0.0, battery_pct=90.0,
                      lat=40.9, lon=29.2, heading_deg=90.0)
        values.update(changes)
        self.conn.execute(
            "INSERT INTO telemetry (flight_id, seq, ts, recv_time, latency_ms, altitude_m, speed_ms,"
            " accel_ms2, battery_pct, lat, lon, heading_deg) VALUES"
            " (:flight_id, :seq, :ts, :recv_time, :latency_ms, :altitude_m, :speed_ms, :accel_ms2,"
            " :battery_pct, :lat, :lon, :heading_deg)", values)

    def test_init_can_run_twice(self):
        init_schema(self.conn)
        init_schema(self.conn)
        count = self.conn.execute("SELECT COUNT(*) FROM flights").fetchone()[0]
        self.assertEqual(count, 1)   # existing data is untouched

    def test_valid_sample_is_accepted(self):
        self.insert_sample()

    def test_range_checks_reject_impossible_values(self):
        bad_values = {"battery_pct": 150.0, "lat": 123.0, "lon": -200.0, "heading_deg": 361.0,
                      "speed_ms": -1.0, "latency_ms": -0.1, "seq": -5}
        for column, value in bad_values.items():
            with self.subTest(column=column):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.insert_sample(**{column: value})

    def test_alarm_severity_and_state_are_checked(self):
        sql = "INSERT INTO alarm_events (flight_id, ts, severity, name, state, message) VALUES (?,?,?,?,?,?)"
        self.conn.execute(sql, (self.flight, 1.0, "WARNING", "X", "RAISED", "ok"))
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(sql, (self.flight, 1.0, "SERIOUS", "X", "RAISED", "bad severity"))
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(sql, (self.flight, 1.0, "WARNING", "X", "MAYBE", "bad state"))

    def test_foreign_key_is_enforced(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.insert_sample(flight_id=999)

    def test_deleting_a_flight_deletes_its_data(self):
        self.conn.execute("INSERT INTO alarm_events (flight_id, ts, severity, name, state, message)"
                          " VALUES (?, 1.0, 'WARNING', 'X', 'RAISED', 'm')", (self.flight,))
        self.conn.execute("DELETE FROM flights WHERE id = ?", (self.flight,))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM telemetry").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM alarm_events").fetchone()[0], 0)

    def test_same_file_hash_cannot_be_stored_twice(self):
        sql = "INSERT INTO flights (label, source_file, file_sha256) VALUES ('a', 'a.csv', 'same')"
        self.conn.execute(sql)
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(sql)

    def test_limits_table_holds_exactly_one_row(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO limits VALUES (2, 1, 1, 1, 1)")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM limits").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
