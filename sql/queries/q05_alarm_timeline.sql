-- Every alarm that was raised, when (seconds after takeoff) and how long it lasted.
-- LEAD() looks at the next event of the same alarm in the same flight:
-- if that event is CLEARED, the difference in time is the alarm duration.
WITH events AS (
    SELECT
        a.*,
        LEAD(a.state) OVER w AS next_state,
        LEAD(a.ts)    OVER w AS next_ts
    FROM alarm_events AS a
    WINDOW w AS (PARTITION BY a.flight_id, a.name ORDER BY a.ts)
)
SELECT
    e.flight_id                                             AS id,
    f.label,
    e.name,
    e.severity,
    ROUND(e.ts - f.started_at, 1)                           AS raised_at_s,
    CASE WHEN e.next_state = 'CLEARED'
         THEN ROUND(e.next_ts - e.ts, 1) END                AS lasted_s
FROM events AS e
JOIN flights AS f ON f.id = e.flight_id
WHERE e.state = 'RAISED'
ORDER BY e.flight_id, e.ts;
