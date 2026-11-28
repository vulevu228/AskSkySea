-- AskSkySea eval: answer key. Run each query in DBeaver (database skysea)
-- and check the result matches the "expected" line. Data: 2026-09-22 .. 2026-10-25, UTC.

-- Q1 Highest average arrivals per day.  Expected: KORD Chicago O'Hare, 1195.1
SELECT airport, name, arrivals_per_day FROM bi.airport_ranking
ORDER BY arrivals_per_day DESC LIMIT 3;

-- Q2 German airport with most arrivals per day.  Expected: EDDF Frankfurt, 591.5
SELECT airport, name, arrivals_per_day FROM bi.airport_ranking
WHERE country = 'DE' ORDER BY arrivals_per_day DESC LIMIT 3;

-- Q3 Port with most seagoing port calls.  Expected: Piraeus GRPIR, 6245
-- Trap: world_rank orders by SHIPS, so Singapore is rank 1 but has only 3070 calls.
SELECT locode, port_name, calls, ships, world_rank FROM bi.port_ranking
ORDER BY calls DESC LIMIT 3;

-- Q4 Hamburg seagoing calls + median stay.  Expected: 974 calls, 11.2 h
SELECT calls, median_stay_h FROM bi.port_ranking WHERE locode = 'DEHAM';

-- Q5 Hamburg seagoing tanker calls.  Expected: 131
-- Trap: without the is_seagoing filter you get 574.
SELECT count(*) FROM gold.ais_port_calls
WHERE locode = 'DEHAM' AND is_seagoing AND ship_category = 'tanker';

-- Q6 Different aircraft with squawk 7700.  Expected: 275 aircraft (279 episodes)
SELECT count(DISTINCT icao24) AS aircraft, count(*) AS episodes
FROM bi.emergencies WHERE squawk = '7700';

-- Q7 Highest confirmed altitude, aircraft only.  Expected: NASA806, 60000 ft
SELECT callsign, max_alt_confirmed_ft, max_alt_confirmed AS metres
FROM gold.opensky_altitude_top WHERE kind = 'aircraft'
ORDER BY max_alt_confirmed DESC LIMIT 3;

-- Q8 Busiest route.  Expected: YMML Melbourne -> YSSY Sydney, 1214
SELECT dep_airport, dep_name, arr_airport, arr_name, flights FROM bi.routes_top
ORDER BY flights DESC LIMIT 3;

-- Q9 Hamburg Airport busiest arrival day.  Expected: tie 2026-10-09 and 2026-10-23, 197 each
-- Note: bi.hamburg_daily counts jet-speed flights only (is_jet_speed).
SELECT day, eddh_arrivals, sky_coverage FROM bi.hamburg_daily
ORDER BY eddh_arrivals DESC LIMIT 3;

-- Q10 Most common KNOWN aircraft type.  Expected: C172, 8928
-- Trap: UNKN 'Unknown type' (27573) is on top but is not a type.
SELECT typecode, model_name, aircraft_seen FROM gold.aircraft_types
ORDER BY aircraft_seen DESC LIMIT 3;
