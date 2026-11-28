-- Lesson 1 follow-up: column comments for every bi view column that had none.
-- Apply as postgres:  psql -U postgres -h localhost -d skysea -f roundB\bi_column_comments.sql
-- Undo: roundB\undo_bi_column_comments.sql  (comments change no data)
-- Rule for every text: unit + subject + UTC + what is filtered out.
-- Written from pg_get_viewdef on 2026-11-28.

-- bi.airport_ranking (jet-speed flights only, whole period)
COMMENT ON COLUMN bi.airport_ranking.arrivals IS 'Number of JET-SPEED flights arriving at this airport over the whole period (count). Ranks are based on this.';
COMMENT ON COLUMN bi.airport_ranking.departures IS 'Number of JET-SPEED flights departing from this airport over the whole period (count). Undercounted (5-min snapshots miss take-offs) - rank by arrivals.';
COMMENT ON COLUMN bi.airport_ranking.days_seen IS 'Number of UTC days with at least one jet-speed arrival or departure at this airport.';
COMMENT ON COLUMN bi.airport_ranking.iata IS '3-letter IATA code as on tickets (HAM). NULL = airport has none.';
COMMENT ON COLUMN bi.airport_ranking.name IS 'Airport name (OurAirports).';
COMMENT ON COLUMN bi.airport_ranking.municipality IS 'City the airport serves. Can be NULL.';
COMMENT ON COLUMN bi.airport_ranking.ap_lat IS 'Airport latitude (degrees).';
COMMENT ON COLUMN bi.airport_ranking.ap_lon IS 'Airport longitude (degrees, negative = west).';
COMMENT ON COLUMN bi.airport_ranking.world_rank IS 'Rank among all airports by total jet-speed ARRIVALS (1 = most). Ties share a rank (rank(), gaps follow).';
COMMENT ON COLUMN bi.airport_ranking.country_rank IS 'Rank within the airport''s country by total jet-speed ARRIVALS (1 = most). Ties share a rank.';

-- bi.coverage_daily
COMMENT ON COLUMN bi.coverage_daily.day IS 'UTC day. Every day of the data period is present (from bi.dim_date), also days with no collection.';
COMMENT ON COLUMN bi.coverage_daily.sky_snapshots IS 'Number of OpenSky snapshots taken that UTC day (max 288 at one per 5 min; 144 at 10-min interval). 0 = no flight data that day.';
COMMENT ON COLUMN bi.coverage_daily.sky_coverage IS 'sky_snapshots / 288, rounded to 2 decimals (0-1, can slightly exceed 1). Share of the day with flight data.';
COMMENT ON COLUMN bi.coverage_daily.sea_windows IS 'Number of AIS listening windows that UTC day (max 288 at one 60-s window per 5 min). 0 = no ship data that day.';
COMMENT ON COLUMN bi.coverage_daily.sea_coverage IS 'sea_windows / 288, rounded to 2 decimals (0-1). Share of the day with ship data.';
COMMENT ON COLUMN bi.coverage_daily.has_forecast IS 'TRUE = some sky or sea hour that day is a forecast, not measured. Currently always FALSE (no forecasts yet).';

-- bi.dim_date
COMMENT ON COLUMN bi.dim_date.day IS 'UTC day, one row per day from the first to the last day with flight or ship data.';
COMMENT ON COLUMN bi.dim_date.year IS 'Calendar year of day.';
COMMENT ON COLUMN bi.dim_date.month IS 'Month number of day (1-12).';
COMMENT ON COLUMN bi.dim_date.year_month IS 'Year and month as text, e.g. 2026-10.';
COMMENT ON COLUMN bi.dim_date.weekday_no IS 'ISO weekday number: 1 = Monday ... 7 = Sunday.';
COMMENT ON COLUMN bi.dim_date.weekday IS 'Short English weekday name (Mon, Tue ...).';
COMMENT ON COLUMN bi.dim_date.is_weekend IS 'TRUE = Saturday or Sunday (weekday_no 6 or 7).';

-- bi.emergencies (copy of gold.opensky_emergencies + airport names)
COMMENT ON COLUMN bi.emergencies.icao24 IS 'Transponder address (hex) = the physical aircraft. Use count(DISTINCT icao24) for "how many aircraft".';
COMMENT ON COLUMN bi.emergencies.episode IS 'Running number of emergency episodes for this aircraft (1, 2, 3). icao24 + episode identify a row.';
COMMENT ON COLUMN bi.emergencies.squawk IS 'Squawk code as TEXT: 7700 general emergency, 7600 radio failure, 7500 hijack.';
COMMENT ON COLUMN bi.emergencies.emergency_type IS 'Readable form of squawk (general emergency / radio failure / hijack).';
COMMENT ON COLUMN bi.emergencies.callsign IS 'Callsign during the episode. Can be NULL.';
COMMENT ON COLUMN bi.emergencies.origin_country IS 'Country the transponder is registered in (NOT where it flew). Full name, e.g. Germany.';
COMMENT ON COLUMN bi.emergencies.start IS 'First snapshot with the squawk (UTC).';
COMMENT ON COLUMN bi.emergencies."end" IS 'Last snapshot with the squawk (UTC). Quote it: "end" is an SQL keyword.';
COMMENT ON COLUMN bi.emergencies.day IS 'UTC day of start.';
COMMENT ON COLUMN bi.emergencies.n_snapshots IS 'Number of snapshots showing the squawk (5-min snapshots; 10-min 5-10 Oct).';
COMMENT ON COLUMN bi.emergencies.lat IS 'Latitude at the first snapshot of the episode.';
COMMENT ON COLUMN bi.emergencies.lon IS 'Longitude at the first snapshot of the episode.';
COMMENT ON COLUMN bi.emergencies.max_alt IS 'Highest altitude during the episode, metres. NULL = no altitude reported.';
COMMENT ON COLUMN bi.emergencies.min_alt IS 'Lowest altitude during the episode, metres.';
COMMENT ON COLUMN bi.emergencies.is_sustained IS 'TRUE = squawk seen in 2+ snapshots. FALSE = one snapshot, often a glitch or a pilot dialling past 7xxx.';
COMMENT ON COLUMN bi.emergencies.dep_airport IS 'Departure airport code of the flight, if known (joins gold.airports).';
COMMENT ON COLUMN bi.emergencies.dep_name IS 'Name of dep_airport. NULL when dep_airport is unknown.';
COMMENT ON COLUMN bi.emergencies.arr_airport IS 'Arrival airport code of the flight, if known - often a diversion.';
COMMENT ON COLUMN bi.emergencies.arr_name IS 'Name of arr_airport. NULL when arr_airport is unknown.';

-- bi.eta_accuracy
COMMENT ON COLUMN bi.eta_accuracy.bucket_no IS 'Sort order of the buckets: 1 = < 6 h, 2 = 6-24 h, 3 = 1-3 days, 4 = > 3 days ahead.';
COMMENT ON COLUMN bi.eta_accuracy.announced_ahead IS 'How far before the real arrival the ETA was first broadcast (lead_h): < 6 h, 6-24 h, 1-3 days, > 3 days.';
COMMENT ON COLUMN bi.eta_accuracy.etas IS 'Number of matched ETAs in this bucket, INCLUDING stale ones.';
COMMENT ON COLUMN bi.eta_accuracy.stale_etas IS 'Of etas, how many were stale (already > 1 h in the past when first sent). Excluded from the error columns.';
COMMENT ON COLUMN bi.eta_accuracy.median_abs_error_h IS 'Median of |real arrival - announced ETA| in HOURS, stale ETAs excluded, 1 decimal.';
COMMENT ON COLUMN bi.eta_accuracy.share_within_2h IS 'Share (0-1) of non-stale ETAs within 2 hours of the real arrival, 2 decimals.';

-- bi.flights_daily (ALL flights unless the column says jet)
COMMENT ON COLUMN bi.flights_daily.day IS 'UTC day of the flight start. Days with no collection have NO row.';
COMMENT ON COLUMN bi.flights_daily.flights IS 'Number of reconstructed flights starting that UTC day, ALL speeds (jets + light aircraft + helicopters).';
COMMENT ON COLUMN bi.flights_daily.jet_flights IS 'Of flights, how many are JET-SPEED (median ground speed >= 100 m/s).';
COMMENT ON COLUMN bi.flights_daily.flights_both_airports IS 'Of flights (all speeds), how many have both departure and arrival airport known.';
COMMENT ON COLUMN bi.flights_daily.median_observed_min IS 'Median minutes we observed a flight that day (all speeds) - NOT the real flight time (coverage holes).';

-- bi.gnss_cells
COMMENT ON COLUMN bi.gnss_cells.day IS 'UTC day.';
COMMENT ON COLUMN bi.gnss_cells.lat IS 'Latitude of the 1x1 degree cell CENTRE (e.g. 54.5 = 54.0-55.0 N).';
COMMENT ON COLUMN bi.gnss_cells.lon IS 'Longitude of the 1x1 degree cell CENTRE (negative = west).';
COMMENT ON COLUMN bi.gnss_cells.aircraft IS 'Distinct airborne aircraft seen in the cell that day (only cells with >= 10 here; gold table also needs >= 3 anomalous).';
COMMENT ON COLUMN bi.gnss_cells.anomalous_aircraft IS 'Of aircraft, how many reported an impossible speed or a position jump (GPS interference sign). Always >= 3.';
COMMENT ON COLUMN bi.gnss_cells.share IS 'anomalous_aircraft / aircraft (0-1, 3 decimals). Compare areas by share, not by count.';

-- bi.hamburg_daily
COMMENT ON COLUMN bi.hamburg_daily.day IS 'UTC day. Every day of the data period is present; days with no collection show 0, not NULL - check the coverage columns.';
COMMENT ON COLUMN bi.hamburg_daily.eddh_arrivals IS 'JET-SPEED flights arriving at Hamburg Airport (EDDH) that UTC day (count). 0 can mean no data - see sky_coverage.';
COMMENT ON COLUMN bi.hamburg_daily.eddh_departures IS 'JET-SPEED flights departing Hamburg Airport (EDDH) that UTC day (count). Undercounted - prefer arrivals.';
COMMENT ON COLUMN bi.hamburg_daily.deham_ship_arrivals IS 'SEAGOING ship port-call arrivals at the Port of Hamburg (DEHAM) that UTC day (count). 0 can mean no data - see sea_coverage.';
COMMENT ON COLUMN bi.hamburg_daily.deham_ships IS 'Distinct SEAGOING ships arriving at DEHAM that UTC day, summed over ship categories (a ship that changed category counts twice).';
COMMENT ON COLUMN bi.hamburg_daily.sky_coverage IS 'Share (0-1) of the day with flight data (from bi.coverage_daily).';
COMMENT ON COLUMN bi.hamburg_daily.sea_coverage IS 'Share (0-1) of the day with ship data (from bi.coverage_daily).';

-- bi.port_calls_daily
COMMENT ON COLUMN bi.port_calls_daily.day IS 'UTC day of the port-call arrival.';
COMMENT ON COLUMN bi.port_calls_daily.locode IS 'UN/LOCODE port code, e.g. DEHAM = Hamburg. NULL = stop at sea / anchorage, no port within 20 km.';
COMMENT ON COLUMN bi.port_calls_daily.ship_category IS 'cargo, tanker, passenger, fishing, tug ... NULL = ship never sent static data.';
COMMENT ON COLUMN bi.port_calls_daily.arrivals IS 'Number of SEAGOING port calls starting that UTC day at this port, in this category.';
COMMENT ON COLUMN bi.port_calls_daily.ships IS 'Distinct SEAGOING ships (mmsi) behind those arrivals. Do not sum across days for distinct ships.';

-- bi.port_ranking (seagoing only, whole period)
COMMENT ON COLUMN bi.port_ranking.calls IS 'Number of SEAGOING port calls at this port over the whole period. Use ORDER BY calls for "most port calls".';
COMMENT ON COLUMN bi.port_ranking.ships IS 'Distinct SEAGOING ships (mmsi) that called here over the whole period. Ranks are based on this.';
COMMENT ON COLUMN bi.port_ranking.median_stay_h IS 'Median stay per call in HOURS, truncated calls (touching the data start/end) excluded, 1 decimal.';
COMMENT ON COLUMN bi.port_ranking.port_name IS 'Port name (UN/LOCODE).';
COMMENT ON COLUMN bi.port_ranking.country IS 'ISO 2-letter country code, e.g. DE = Germany.';
COMMENT ON COLUMN bi.port_ranking.port_lat IS 'Port latitude (LOCODE point, can be off by a few km).';
COMMENT ON COLUMN bi.port_ranking.port_lon IS 'Port longitude (LOCODE point, can be off by a few km).';
COMMENT ON COLUMN bi.port_ranking.world_rank IS 'Rank among all ports by distinct SHIPS (1 = most), NOT by calls. Ties share a rank.';
COMMENT ON COLUMN bi.port_ranking.country_rank IS 'Rank within the port''s country by distinct SHIPS (1 = most), NOT by calls. Ties share a rank.';

-- bi.routes_top (jet-speed, dep <> arr, >= 10 flights)
COMMENT ON COLUMN bi.routes_top.dep_airport IS 'Departure airport code (joins gold.airports). Round trips (dep = arr) are excluded.';
COMMENT ON COLUMN bi.routes_top.arr_airport IS 'Arrival airport code (joins gold.airports).';
COMMENT ON COLUMN bi.routes_top.flights IS 'Number of JET-SPEED flights dep_airport -> arr_airport over the whole period (>= 10). Only flights with both airports known.';
COMMENT ON COLUMN bi.routes_top.dep_name IS 'Departure airport name.';
COMMENT ON COLUMN bi.routes_top.dep_country IS 'Departure airport ISO 2-letter country code.';
COMMENT ON COLUMN bi.routes_top.dep_lat IS 'Departure airport latitude.';
COMMENT ON COLUMN bi.routes_top.dep_lon IS 'Departure airport longitude.';
COMMENT ON COLUMN bi.routes_top.arr_name IS 'Arrival airport name.';
COMMENT ON COLUMN bi.routes_top.arr_country IS 'Arrival airport ISO 2-letter country code.';
COMMENT ON COLUMN bi.routes_top.arr_lat IS 'Arrival airport latitude.';
COMMENT ON COLUMN bi.routes_top.arr_lon IS 'Arrival airport longitude.';

-- view comment: add the round-trip exclusion that was missing
COMMENT ON VIEW bi.routes_top IS
'One row per airport pair (departure -> arrival, direction matters) with at least 10 JET-SPEED flights over the whole period; flights = count. A -> B and B -> A are separate rows. Round trips (same departure and arrival airport) are excluded.';
