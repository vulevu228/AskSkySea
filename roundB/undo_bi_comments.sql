-- Undo roundB/bi_comments.sql: back to the Round A state (bi views had no comments).
DO $$ DECLARE r record; BEGIN
  FOR r IN SELECT c.oid::regclass AS v FROM pg_class c WHERE c.relnamespace = 'bi'::regnamespace AND c.relkind = 'v' LOOP
    EXECUTE format('COMMENT ON VIEW %s IS NULL', r.v);
  END LOOP;
END $$;
COMMENT ON COLUMN bi.airport_ranking.airport IS NULL;
COMMENT ON COLUMN bi.airport_ranking.arrivals_per_day IS NULL;
COMMENT ON COLUMN bi.airport_ranking.country IS NULL;
COMMENT ON COLUMN bi.port_ranking.locode IS NULL;
COMMENT ON COLUMN gold.aircraft_types.typecode IS 'ICAO type designator. Primary key.';
