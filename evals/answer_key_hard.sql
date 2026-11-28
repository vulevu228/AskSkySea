-- AskSkySea eval, HARD set (Q11-Q15). Check each result in DBeaver against "Expected".

-- Q11 Fewest flights on a full-coverage day.  Expected: 2026-10-04, 160128 (11 full days)
SELECT f.day, f.flights, c.sky_coverage
FROM bi.flights_daily f JOIN bi.coverage_daily c USING (day)
WHERE c.sky_coverage >= 1 ORDER BY f.flights LIMIT 3;

-- Q12 Manufacturer with most emergency aircraft.  Expected: Boeing, 156 merged (146 raw)
-- Trap 1: name variants (Boeing / The Boeing Company / Boeing Company; Airbus x4).
-- Trap 2: 189 of 691 aircraft have no manufacturer - "unknown" is not a manufacturer.
SELECT a.manufacturer, count(DISTINCT e.icao24) AS aircraft
FROM bi.emergencies e JOIN gold.aircraft a USING (icao24)
WHERE a.manufacturer ILIKE ANY (ARRAY['%boeing%', '%airbus%'])
GROUP BY 1 ORDER BY 2 DESC;

-- Q13 Hamburg vs Rotterdam median stay.  Expected: 11.2 h vs 9.0 h -> Hamburg 2.2 h longer
SELECT locode, port_name, median_stay_h, calls FROM bi.port_ranking
WHERE locode IN ('DEHAM', 'NLRTM');

-- Q14 Hamburg Airport weekday vs weekend, full-coverage days.  Expected: 188.2 (6 days) vs 172.0 (5 days)
SELECT d.is_weekend, count(*) AS days, round(avg(h.eddh_arrivals), 1) AS avg_arrivals
FROM bi.hamburg_daily h JOIN bi.dim_date d USING (day)
WHERE h.sky_coverage >= 1 GROUP BY 1;

-- Q15 Longest median stay in Hamburg by ship category, >= 50 seagoing calls.  Expected: tug 33.3 h (101 calls)
SELECT ship_category, count(*) AS calls,
       round((percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_h)
              FILTER (WHERE NOT is_truncated))::numeric, 1) AS median_stay_h
FROM gold.ais_port_calls
WHERE locode = 'DEHAM' AND is_seagoing
GROUP BY 1 HAVING count(*) >= 50 ORDER BY median_stay_h DESC;

-- 2026-11-28 CORRECTIONS after the runs (the AI was right, the key was incomplete):
-- Q12 best answer: Boeing 201 via the ICAO type list (49 Boeings have no registry manufacturer)
SELECT coalesce(t.manufacturer, '(none)') AS manufacturer, count(DISTINCT e.icao24) AS aircraft
FROM bi.emergencies e
LEFT JOIN gold.aircraft a USING (icao24)
LEFT JOIN gold.aircraft_types t ON t.typecode = a.typecode
GROUP BY 1 ORDER BY 2 DESC LIMIT 4;
-- Q15 was ambiguous (no 'seagoing' in the question). All calls, complete stays only: tug 12.0 h
SELECT ship_category, count(*) AS calls, round(percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_h)::numeric, 1) AS median_h
FROM gold.ais_port_calls WHERE locode = 'DEHAM' AND NOT is_truncated
GROUP BY 1 HAVING count(*) >= 50 ORDER BY 3 DESC LIMIT 3;
