-- Round B semantic layer: descriptions on the 11 bi views (+ key columns).
-- Apply as postgres AFTER Round A:  psql -U postgres -d skysea -f roundB\bi_comments.sql
-- Undo: COMMENT ON VIEW bi.x IS NULL;  (comments change no data)
-- Rule for every text: unit + subject + UTC + what is filtered out.

COMMENT ON VIEW bi.airport_ranking IS
'One row per airport: total arrivals/departures of JET-SPEED flights (is_jet_speed) over the whole data period (2026-09-22..2026-10-25, UTC), arrivals per day seen, and ranks. world_rank/country_rank rank by TOTAL arrivals, not per day. Use for "busiest airport" questions.';
COMMENT ON COLUMN bi.airport_ranking.airport IS 'ICAO airport code, e.g. EDDH = Hamburg, EDDF = Frankfurt.';
COMMENT ON COLUMN bi.airport_ranking.arrivals_per_day IS 'Jet-speed arrivals divided by days_seen (days with any traffic at this airport). Unit: flights per day.';
COMMENT ON COLUMN bi.airport_ranking.country IS 'ISO 2-letter country code, e.g. DE = Germany.';

COMMENT ON VIEW bi.coverage_daily IS
'One row per UTC day: how complete the data collection was. Coverage = share of the 288 possible 5-minute slots per day that were collected (1.00 = full day, 0.02 = almost nothing). Check this before comparing days: low-coverage days undercount.';

COMMENT ON VIEW bi.dim_date IS 'Calendar: one row per UTC day in the data period, with weekday (ISO 1 = Monday) and is_weekend.';

COMMENT ON VIEW bi.emergencies IS
'One row per emergency EPISODE (an aircraft squawking 7700 general emergency, 7600 radio failure or 7500 hijack). One aircraft (icao24) can have several episodes: for "how many aircraft" use count(DISTINCT icao24), for "how many episodes" use count(*). is_sustained = squawk held over several snapshots (single-snapshot ones are often glitches). Altitudes in metres.';

COMMENT ON VIEW bi.eta_accuracy IS
'AIS ship ETA accuracy, one row per bucket of how far ahead the ETA was announced (< 6 h, 6-24 h, 1-3 days, > 3 days). median_abs_error_h = median of |announced ETA - real arrival| in HOURS, stale ETAs excluded. share_within_2h = share (0-1) of ETAs within 2 hours.';

COMMENT ON VIEW bi.flights_daily IS
'One row per UTC day that has flights: number of flights (all, jet-speed, with both airports known) and median observed minutes. Days with no collection are MISSING (21 of 34 days present); check bi.coverage_daily before comparing days.';

COMMENT ON VIEW bi.gnss_cells IS
'GPS/GNSS interference map: one row per UTC day and 1x1 degree cell (lat/lon = cell centre) with at least 10 aircraft; share = anomalous_aircraft / aircraft (0-1).';

COMMENT ON VIEW bi.hamburg_daily IS
'One row per UTC day for Hamburg: eddh_* = Hamburg Airport (EDDH) JET-SPEED arrivals/departures; deham_* = Port of Hamburg (DEHAM) SEAGOING ship arrivals and distinct ships. Includes coverage columns (0-1). Several days can tie for the maximum - report all of them.';

COMMENT ON VIEW bi.port_calls_daily IS
'One row per UTC day + port (UN/LOCODE, e.g. DEHAM = Hamburg) + ship category: SEAGOING port-call arrivals and distinct ships (gold.ais_port_calls.is_seagoing = true; non-seagoing calls are excluded).';

COMMENT ON VIEW bi.port_ranking IS
'One row per port: SEAGOING port calls, distinct ships, median stay in HOURS (truncated calls excluded) over the whole period. IMPORTANT: world_rank and country_rank rank by number of SHIPS, not by calls - for "most port calls" ORDER BY calls. For calls by a ship category use gold.ais_port_calls with is_seagoing = true.';
COMMENT ON COLUMN bi.port_ranking.locode IS 'UN/LOCODE port code, e.g. DEHAM = Hamburg, GRPIR = Piraeus, SGSIN = Singapore.';

COMMENT ON VIEW bi.routes_top IS
'One row per airport pair (departure -> arrival, direction matters) with at least 10 JET-SPEED flights over the whole period; flights = count. A -> B and B -> A are separate rows.';

-- gold: gold.ais_port_calls.is_seagoing already has a good comment (valid IMO number) - left as is.
-- typecode: extend the existing 'ICAO type designator. Primary key.' (kept), add the UNKN trap.
COMMENT ON COLUMN gold.aircraft_types.typecode IS 'ICAO type designator. Primary key. E.g. C172 = Cessna 172. UNKN = unknown type (not a real type - exclude for "most common type").';
