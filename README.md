# Flight Data Warehouse (SQL)

Loads the CSV logs of the UAV ground station into a SQLite database and analyses many flights at once with SQL: link quality, altitude and speed statistics, climb rates, time outside the limits and alarm timelines.

It is the fourth part of a small UAV data pipeline:

```
C flight core / Python simulator -> Python ground station -> CSV logs -+-> Java Flight Log Analyzer   (one flight)
(uav-flight-core-c)                 (telemetry-ground-station)         +-> this project              (many flights, SQL)
```

Python standard library only (`sqlite3`), no packages to install. The SQL is plain standard SQL with window functions, so it also works on PostgreSQL with small changes.

## Database design

```mermaid
erDiagram
    flights ||--o{ telemetry : "has samples"
    flights ||--o{ alarm_events : "has alarms"
    flights {
        INTEGER id PK
        TEXT label
        TEXT source_file
        TEXT file_sha256 UK
        REAL started_at
        REAL ended_at
    }
    telemetry {
        INTEGER id PK
        INTEGER flight_id FK
        INTEGER seq
        REAL ts
        REAL altitude_m
        REAL speed_ms
        REAL battery_pct
        REAL lat
        REAL lon
    }
    alarm_events {
        INTEGER id PK
        INTEGER flight_id FK
        REAL ts
        TEXT severity
        TEXT name
        TEXT state
    }
```

- **Constraints keep bad data out:** `CHECK` rules (battery 0 to 100, latitude -90 to 90, severity and state from fixed lists, speed not negative), foreign keys with `ON DELETE CASCADE`, a unique file hash so the same recording cannot be imported twice, and a single-row `limits` table
- **Index** on `(flight_id, ts)`: nearly every query filters by flight and time
- **Views** (`sql/02_views.sql`) hold the analysis logic once, so queries stay short:

| View | What it gives |
| --- | --- |
| `v_sample_steps` | every sample with the previous and next sample (`LAG`, `LEAD`) |
| `v_flight_summary` | one row per flight: duration, packet loss, statistics, battery drain, distance |
| `v_latency` | mean, 95th percentile (nearest rank) and max latency |
| `v_vertical_speed` | climb rate over a 5 second window (single steps are too noisy) |
| `v_limit_violations` | samples and seconds outside the altitude, speed and battery limits |

## Usage

```
python -m fdw import-all data              load all sample flights into flights.db
python -m fdw list                         overview of all flights
python -m fdw query                        list the saved queries
python -m fdw query q02_link_quality       run one saved query
python -m fdw query --file my_query.sql    run your own SQL file (read-only)
python -m fdw import my_flight_telemetry.csv --alarms my_flight_alarms.csv --label test_1
python -m fdw benchmark                    show what the index does
```

On Windows, `demo.bat` loads the samples and prints two reports, `test.bat` runs the tests.

Example (`python -m fdw query q02_link_quality`), the five flights in `data/` were recorded with the real ground station:

```
id  label        lost_packets  loss_pct  restarts  max_gap_s  lat_mean_ms  lat_p95_ms  lat_max_ms
--  -----------  ------------  --------  --------  ---------  -----------  ----------  ----------
 3  lossy_link             85      29.5         0        0.6         0.19        0.28        1.16
 4  low_battery            34       8.6         0        3.1         0.19        0.26        0.48
 2  link_outage             9       3.6         0          5         0.21        0.29        2.02
 5  normal                  3         1         0        0.2          0.2        0.28        2.02
 1  clean                   0         0         0        0.1         0.21        0.33        2.49
```

## Saved queries (`sql/queries/`)

| Query | Technique |
| --- | --- |
| `q01_overview` | view, rounding, ordering |
| `q02_link_quality` | join of two views, sorting |
| `q03_time_blocks` | `GROUP BY` on a computed value (15 second blocks) |
| `q04_limit_violations` | filtering a `UNION ALL` view |
| `q05_alarm_timeline` | CTE with `LEAD` over `PARTITION BY`: how long each alarm lasted |

## What the index does

`python -m fdw benchmark` builds 200,000 synthetic samples and runs the same query with and without `idx_telemetry_flight_ts`:

```
WITH index:     SEARCH telemetry USING INDEX idx_telemetry_flight_ts (flight_id=? AND ts>? AND ts<?)   0.005 s
WITHOUT index:  SCAN telemetry                                                                          0.555 s
```

The index makes this query about 100 times faster (numbers differ per computer).

## Tests

```
python -m unittest discover -s tests -v
```

50 tests on in-memory databases:

- schema: every constraint rejects bad data, foreign keys and cascade delete work, init can run twice
- importer: damaged lines are skipped and counted, a rule violation rolls back the **whole** import (no half-imported flight), duplicate files are refused, BOM and CRLF files work
- views: packet loss and sender restarts, distance, latency percentile, limit violations, vertical speed (a constant climb of 2 m/s gives exactly 2 m/s, noise is smoothed)
- CLI: the full workflow, read-only queries cannot change data, SQL errors are reported
- **cross-check:** for the same recording the SQL results (packets, loss, altitude, battery, distance, latency, limit violations) match the report of the Java Flight Log Analyzer

## Design notes

- **Transactions:** an import is one transaction. Either everything is stored or nothing
- **Read-only queries:** the `query` command opens the database in read-only mode, so a query can never change the data
- **Foreign keys are off by default in SQLite**, so every connection runs `PRAGMA foreign_keys = ON`
- **Distance in SQL:** SQLite has no guaranteed trigonometry, so `haversine()` is registered as a user-defined SQL function
- **Percentile without a function:** the 95th percentile uses `ROW_NUMBER()` and integer arithmetic for `ceil(0.95 * n)`
- **Noise:** the altitude sensor has about 1 m of noise per sample, so the vertical speed from single steps would be wrong by up to 10 m/s. The view compares each sample with the one 5 seconds earlier instead

## Roadmap

- [x] Schema with constraints, views, five saved queries, importer, CLI, tests, index benchmark
- [x] Cross-check with the Java analyzer
- [ ] Steepest climb and descent per flight
- [ ] Rank flights by battery drain
- [ ] Longest link gap per flight, with the time it happened
- [ ] Port to PostgreSQL
