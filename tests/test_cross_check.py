"""The SQL results must agree with the Java Flight Log Analyzer.

The reference numbers below are the report that the Java tool prints for
low_battery_telemetry.csv (the same recording is its sample-data file).
The Java report rounds to one decimal, so the tolerances are small but not zero.
"""
import unittest

from helpers import ROOT, new_db
from fdw.importer import import_flight


class JavaCrossCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn = new_db()
        cls.addClassCleanup(cls.conn.close)
        data = ROOT / "data"
        import_flight(cls.conn, data / "low_battery_telemetry.csv", data / "low_battery_alarms.csv", "low_battery")
        cls.summary = cls.conn.execute("SELECT * FROM v_flight_summary").fetchone()
        cls.latency = cls.conn.execute("SELECT * FROM v_latency").fetchone()
        cls.violations = {r["condition"]: (r["samples"], r["seconds"])
                          for r in cls.conn.execute("SELECT * FROM v_limit_violations")}

    def test_packets_and_duration(self):
        self.assertEqual(self.summary["samples"], 360)
        self.assertEqual(self.summary["lost_packets"], 34)
        self.assertAlmostEqual(self.summary["loss_pct"], 8.6, delta=0.05)
        self.assertAlmostEqual(self.summary["duration_s"], 42.4, delta=0.05)
        self.assertAlmostEqual(self.summary["max_gap_s"], 3.1, delta=0.05)

    def test_altitude_and_speed(self):
        s = self.summary
        for actual, expected in ((s["alt_min"], 119.7), (s["alt_avg"], 141.1), (s["alt_max"], 151.4),
                                 (s["speed_min"], 19.4), (s["speed_avg"], 23.3), (s["speed_max"], 25.4)):
            self.assertAlmostEqual(actual, expected, delta=0.05)

    def test_battery(self):
        s = self.summary
        self.assertAlmostEqual(s["battery_start_pct"], 99.8, delta=0.05)
        self.assertAlmostEqual(s["battery_end_pct"], 1.5, delta=0.05)
        self.assertAlmostEqual(s["battery_drain_pct_per_min"], 139.02, delta=0.1)

    def test_distance(self):
        self.assertAlmostEqual(self.summary["distance_m"], 915, delta=0.5)
        self.assertAlmostEqual(self.summary["mean_ground_speed_ms"], 21.6, delta=0.05)

    def test_latency(self):
        self.assertAlmostEqual(self.latency["latency_mean_ms"], 0.19, delta=0.005)
        self.assertAlmostEqual(self.latency["latency_p95_ms"], 0.26, delta=0.005)
        self.assertAlmostEqual(self.latency["latency_max_ms"], 0.48, delta=0.005)

    def test_limit_violations(self):
        for condition, samples, seconds in (("altitude_above", 229, 25.1), ("speed_above", 109, 12.0),
                                            ("battery_below", 69, 7.3), ("altitude_below", 0, 0.0)):
            self.assertEqual(self.violations[condition][0], samples, condition)
            self.assertAlmostEqual(self.violations[condition][1], seconds, delta=0.05, msg=condition)


if __name__ == "__main__":
    unittest.main()
