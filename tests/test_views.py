import unittest

from helpers import add_flight, new_db, sample, summary


class SummaryViewTests(unittest.TestCase):
    def setUp(self):
        self.conn = new_db()
        self.addCleanup(self.conn.close)

    def test_duration_and_basic_counts(self):
        fid = add_flight(self.conn, [sample(i + 1, float(i)) for i in range(4)])
        row = summary(self.conn, fid)
        self.assertEqual(row["samples"], 4)
        self.assertAlmostEqual(row["duration_s"], 3.0)
        self.assertEqual(row["lost_packets"], 0)
        self.assertAlmostEqual(row["loss_pct"], 0.0)

    def test_lost_packets_come_from_sequence_gaps(self):
        fid = add_flight(self.conn, [sample(s, float(i)) for i, s in enumerate([1, 2, 3, 6, 7])])
        row = summary(self.conn, fid)
        self.assertEqual(row["lost_packets"], 2)
        self.assertAlmostEqual(row["loss_pct"], 100.0 * 2 / 7)

    def test_sender_restart_is_not_counted_as_loss(self):
        samples = [sample(100 + i, float(i)) for i in range(5)] + [sample(1 + i, 10.0 + i) for i in range(5)]
        row = summary(self.conn, add_flight(self.conn, samples))
        self.assertEqual(row["sender_restarts"], 1)
        self.assertEqual(row["lost_packets"], 0)

    def test_altitude_and_speed_statistics(self):
        samples = [sample(i, float(i), alt=i * 10.0, speed=20.0 + i) for i in range(11)]
        row = summary(self.conn, add_flight(self.conn, samples))
        self.assertEqual((row["alt_min"], row["alt_max"]), (0.0, 100.0))
        self.assertAlmostEqual(row["alt_avg"], 50.0)
        self.assertEqual(row["speed_max"], 30.0)

    def test_battery_drain_per_minute(self):
        samples = [sample(1, 0.0, battery=100.0), sample(2, 60.0, battery=90.0)]
        row = summary(self.conn, add_flight(self.conn, samples))
        self.assertEqual((row["battery_start_pct"], row["battery_end_pct"]), (100.0, 90.0))
        self.assertAlmostEqual(row["battery_drain_pct_per_min"], 10.0)

    def test_distance_follows_the_gps_track(self):
        samples = [sample(i, float(i), lat=40.0 + i * 0.001, lon=29.0) for i in range(4)]
        row = summary(self.conn, add_flight(self.conn, samples))
        self.assertAlmostEqual(row["distance_m"], 333.58, delta=0.5)         # 3 x 0.001 degrees
        self.assertAlmostEqual(row["mean_ground_speed_ms"], 111.19, delta=0.2)

    def test_longest_gap(self):
        times = [0.0, 0.1, 0.2, 2.2, 2.3]
        row = summary(self.conn, add_flight(self.conn, [sample(i + 1, t) for i, t in enumerate(times)]))
        self.assertAlmostEqual(row["max_gap_s"], 2.0)

    def test_flights_do_not_mix(self):
        first = add_flight(self.conn, [sample(i + 1, float(i), alt=100.0) for i in range(3)], label="a", flight_id=1)
        second = add_flight(self.conn, [sample(i + 1, float(i), alt=200.0) for i in range(5)], label="b", flight_id=2)
        self.assertEqual(summary(self.conn, first)["alt_avg"], 100.0)
        self.assertEqual(summary(self.conn, second)["alt_avg"], 200.0)
        self.assertEqual(summary(self.conn, second)["samples"], 5)


class LatencyViewTests(unittest.TestCase):
    def test_mean_p95_and_max(self):
        conn = new_db()
        self.addCleanup(conn.close)
        fid = add_flight(conn, [sample(i, float(i), latency=float(i)) for i in range(1, 21)])
        row = conn.execute("SELECT * FROM v_latency WHERE flight_id = ?", (fid,)).fetchone()
        self.assertAlmostEqual(row["latency_mean_ms"], 10.5)
        self.assertEqual(row["latency_p95_ms"], 19.0)       # nearest rank: ceil(0.95 * 20) = 19th value
        self.assertEqual(row["latency_max_ms"], 20.0)


class ViolationViewTests(unittest.TestCase):
    def violations(self, samples):
        conn = new_db()
        self.addCleanup(conn.close)
        fid = add_flight(conn, samples)
        rows = conn.execute("SELECT condition, samples, seconds FROM v_limit_violations WHERE flight_id = ?",
                            (fid,)).fetchall()
        return {r["condition"]: (r["samples"], r["seconds"]) for r in rows}

    def test_samples_and_seconds_above_a_limit(self):
        altitudes = [100, 150, 150, 150, 100]
        result = self.violations([sample(i + 1, i * 0.1, alt=a) for i, a in enumerate(altitudes)])
        samples, seconds = result["altitude_above"]
        self.assertEqual(samples, 3)
        self.assertAlmostEqual(seconds, 0.3)
        self.assertEqual(result["altitude_below"], (0, 0))

    def test_long_gaps_are_not_counted_as_time_outside_the_limit(self):
        result = self.violations([sample(1, 0.0, alt=150), sample(2, 10.0, alt=100)])
        self.assertEqual(result["altitude_above"][0], 1)
        self.assertEqual(result["altitude_above"][1], 0)

    def test_other_conditions(self):
        result = self.violations([sample(1, 0.0, speed=30.0, battery=10.0, alt=50.0),
                                  sample(2, 0.5, speed=30.0, battery=10.0, alt=50.0),
                                  sample(3, 1.0)])
        self.assertEqual(result["speed_above"][0], 2)
        self.assertEqual(result["battery_below"][0], 2)
        self.assertEqual(result["altitude_below"][0], 2)
        self.assertAlmostEqual(result["speed_above"][1], 1.0)


class VerticalSpeedViewTests(unittest.TestCase):
    def test_constant_climb_gives_constant_vertical_speed(self):
        conn = new_db()
        self.addCleanup(conn.close)
        fid = add_flight(conn, [sample(i, i * 0.1, alt=100 + 2.0 * i * 0.1) for i in range(101)])   # 2 m/s for 10 s
        rows = conn.execute("SELECT ts, vertical_speed_ms FROM v_vertical_speed WHERE flight_id = ?",
                            (fid,)).fetchall()
        self.assertTrue(rows)
        for row in rows:
            self.assertAlmostEqual(row["vertical_speed_ms"], 2.0, places=6)
        self.assertGreaterEqual(rows[0]["ts"] - 1000.0, 4.0)       # needs at least 4 s of history

    def test_noise_is_smoothed_by_the_window(self):
        conn = new_db()
        self.addCleanup(conn.close)
        noise = [0.5, -0.5] * 60
        fid = add_flight(conn, [sample(i, i * 0.1, alt=100 + n) for i, n in enumerate(noise)])
        speeds = [r[0] for r in conn.execute(
            "SELECT vertical_speed_ms FROM v_vertical_speed WHERE flight_id = ?", (fid,))]
        self.assertTrue(speeds)
        self.assertLess(max(abs(v) for v in speeds), 0.5)           # single steps would be +/-10 m/s


if __name__ == "__main__":
    unittest.main()
