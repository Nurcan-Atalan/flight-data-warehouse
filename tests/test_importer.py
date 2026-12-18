import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, new_db
from fdw.importer import (DuplicateFlightError, FlightImportError, import_directory, import_flight)

HEADER = "recv_time,latency_ms,seq,timestamp,altitude_m,speed_ms,accel_ms2,battery_pct,lat,lon,heading_deg"
ALARM_HEADER = "time,severity,name,state,message"


def line(seq, t, battery=90.0, lat=40.9):
    return f"{t},0.2,{seq},{t},100.0,20.0,0.0,{battery},{lat},29.2,90.0"


class ImporterTests(unittest.TestCase):
    def setUp(self):
        self.conn = new_db()
        self.addCleanup(self.conn.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, text):
        path = self.dir / name
        path.write_text(text, encoding="utf-8", newline="")
        return path

    def count(self, table):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def test_good_file_is_imported(self):
        path = self.write("a.csv", "\r\n".join([HEADER, line(1, 10.0), line(2, 10.1), line(3, 10.2)]) + "\r\n")
        result = import_flight(self.conn, path, label="demo")
        self.assertEqual((result.samples, result.alarms, result.skipped_lines), (3, 0, 0))
        flight = self.conn.execute("SELECT * FROM flights").fetchone()
        self.assertEqual(flight["label"], "demo")
        self.assertAlmostEqual(flight["started_at"], 10.0)
        self.assertAlmostEqual(flight["ended_at"], 10.2)

    def test_alarms_are_imported_with_the_flight(self):
        telemetry = self.write("a.csv", "\n".join([HEADER, line(1, 10.0), line(2, 10.1)]) + "\n")
        alarms = self.write("a_alarms.csv", "\n".join([
            ALARM_HEADER, '10.05,WARNING,OVERSPEED,RAISED,"Speed 25 m/s, limit 24.5"']) + "\n")
        result = import_flight(self.conn, telemetry, alarms)
        self.assertEqual(result.alarms, 1)
        message = self.conn.execute("SELECT message FROM alarm_events").fetchone()[0]
        self.assertEqual(message, "Speed 25 m/s, limit 24.5")

    def test_damaged_lines_are_skipped_and_counted(self):
        path = self.write("a.csv", "\n".join([
            HEADER, line(1, 10.0), "this,is,not,valid", "1,2,x,4,5,6,7,8,9,10,11", line(2, 10.1), ""]))
        result = import_flight(self.conn, path)
        self.assertEqual(result.samples, 2)
        self.assertEqual(result.skipped_lines, 2)

    def test_rule_violation_rolls_back_everything(self):
        path = self.write("a.csv", "\n".join([HEADER, line(1, 10.0), line(2, 10.1), line(3, 10.2, battery=150.0)]))
        with self.assertRaises(FlightImportError):
            import_flight(self.conn, path)
        self.assertEqual(self.count("flights"), 0)      # no half-imported flight
        self.assertEqual(self.count("telemetry"), 0)

    def test_same_file_cannot_be_imported_twice(self):
        path = self.write("a.csv", "\n".join([HEADER, line(1, 10.0), line(2, 10.1)]))
        import_flight(self.conn, path)
        with self.assertRaises(DuplicateFlightError):
            import_flight(self.conn, path)
        self.assertEqual(self.count("flights"), 1)

    def test_missing_column_is_reported(self):
        path = self.write("a.csv", "seq,timestamp\n1,2\n")
        with self.assertRaises(FlightImportError):
            import_flight(self.conn, path)

    def test_empty_file_and_header_only_file(self):
        with self.assertRaises(FlightImportError):
            import_flight(self.conn, self.write("empty.csv", ""))
        with self.assertRaises(FlightImportError):
            import_flight(self.conn, self.write("header.csv", HEADER + "\n"))

    def test_byte_order_mark_in_header_is_accepted(self):
        path = self.write("bom.csv", "\ufeff" + "\n".join([HEADER, line(1, 10.0)]) + "\n")
        self.assertEqual(import_flight(self.conn, path).samples, 1)

    def test_import_directory_loads_the_sample_flights(self):
        results, messages = import_directory(self.conn, ROOT / "data")
        self.assertEqual(len(results), 5)
        self.assertEqual(messages, [])
        self.assertEqual(self.count("flights"), 5)
        again, messages = import_directory(self.conn, ROOT / "data")
        self.assertEqual(again, [])
        self.assertEqual(len(messages), 5)               # all skipped as duplicates
        self.assertEqual(self.count("flights"), 5)


if __name__ == "__main__":
    unittest.main()
