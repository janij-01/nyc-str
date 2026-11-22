-- Clean layer, step 1: schema, helper functions and the borough lookup.
-- The clean schema is derived data, rebuilt from raw and staging on every run.
-- Raw tables are never modified.

DROP SCHEMA IF EXISTS clean CASCADE;
CREATE SCHEMA clean;
COMMENT ON SCHEMA clean IS 'Typed, keyed and de-duplicated tables built from raw and staging; rebuilt by run_cleaning.py';

-- Safe casts: a value that does not fit the type becomes NULL instead of failing,
-- so a single bad value never removes a record. Every such NULL is counted in audit.quality_log.
CREATE FUNCTION clean.try_bigint(t text) RETURNS bigint LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE WHEN btrim(t) ~ '^-?\d{1,19}$' THEN    -- nested CASE: the cast only runs on digits
           CASE WHEN btrim(t)::numeric BETWEEN -9223372036854775808 AND 9223372036854775807
                THEN btrim(t)::bigint END END $$;

CREATE FUNCTION clean.try_int(t text) RETURNS integer LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE WHEN btrim(t) ~ '^-?\d{1,9}$' THEN btrim(t)::integer END $$;

CREATE FUNCTION clean.try_numeric(t text) RETURNS numeric LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE WHEN btrim(t) ~ '^-?\d+(\.\d+)?$' THEN btrim(t)::numeric END $$;

-- Prices are published as text such as "$1,200.00".
CREATE FUNCTION clean.try_money(t text) RETURNS numeric LANGUAGE sql IMMUTABLE AS $$
  SELECT clean.try_numeric(regexp_replace(t, '[$,]', '', 'g')) $$;

-- Dates arrive as ISO (2026-09-14, or 2031-03-23 00:00:00) or US style (3/23/2031).
CREATE FUNCTION clean.try_date(t text) RETURNS date LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE s text := btrim(t);
BEGIN
  IF s ~ '^\d{4}-\d{2}-\d{2}' THEN RETURN left(s, 10)::date; END IF;
  IF s ~ '^\d{1,2}/\d{1,2}/\d{4}$' THEN RETURN to_date(s, 'MM/DD/YYYY'); END IF;
  RETURN NULL;
EXCEPTION WHEN others THEN RETURN NULL;   -- e.g. 2026-02-30
END $$;

CREATE FUNCTION clean.try_bool(t text) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE lower(btrim(t)) WHEN 't' THEN true WHEN 'true' THEN true
                              WHEN 'f' THEN false WHEN 'false' THEN false END $$;

-- ZIP codes may arrive as 10001, 10001.0 (Excel) or 10001-1234.
CREATE FUNCTION clean.zip5(t text) RETURNS char(5) LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE WHEN btrim(t) ~ '^\d{5}(\.0|-\d{4})?$' THEN left(btrim(t), 5) END $$;

-- Sources spell boroughs differently (Manhattan, MANHATTAN, Unspecified); one lookup gives one key.
CREATE TABLE clean.borough (
  borough_code char(2) PRIMARY KEY,
  borough_name text NOT NULL UNIQUE
);
INSERT INTO clean.borough VALUES
  ('MN', 'Manhattan'), ('BK', 'Brooklyn'), ('QN', 'Queens'), ('BX', 'Bronx'), ('SI', 'Staten Island');
COMMENT ON TABLE clean.borough IS 'Team lookup that reconciles borough spellings across Inside Airbnb, OSE and 311';
