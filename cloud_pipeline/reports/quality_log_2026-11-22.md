# Data quality log, run 2026-11-22 16:12:11

| Check | Dataset | Severity | Issue | Rows | Example | Handling |
| --- | --- | --- | --- | --- | --- | --- |
| C00 | All raw tables | CRITICAL | Expected raw table missing | 0 |  | Stop. Run ingest_postgres.py first. |
| C01 | All raw tables | CRITICAL | Raw table row count differs from its source file | 0 |  | Stop. Reload with ingest_postgres.py; never clean a partial load. |
| C02 | Inside Airbnb listings | CRITICAL | Listing id missing or not numeric (primary key) | 0 |  | Stop. Without an id a listing cannot be tracked across snapshots or joined. |
| C03 | Inside Airbnb listings | CRITICAL | Quarterly snapshot with fewer than 1,000 listings | 0 |  | Stop. A near-empty snapshot means a truncated download. |
| C04 | NYC OSE registrations | CRITICAL | No registration numbers found under the detected header | 0 |  | Stop. The sheet layout changed; fix the header detection. |
| C05 | NYC 311 (MongoDB) | CRITICAL | Request without a numeric unique_key | 0 |  | Stop. unique_key is the only identifier of a 311 request. |
| C06 | Zillow ZORI | CRITICAL | No NYC ZIP codes in the rent file | 0 |  | Stop. Wrong file or changed layout. |
| C07 | NYC 311 (MongoDB) | CRITICAL | Staging rows differ from MongoDB documents | 0 |  | Stop. Rerun the flatten step. |
| S01 | NYC 311 (MongoDB) | INFO | Noise complaints outside the MongoDB window (Atlas 512 MB limit) | 376,089 |  | Not loaded into MongoDB; kept unchanged in the raw 311 file. All short-term rental complaints are loaded. |
| M03 | NYC MODZCTA (MongoDB) | INFO | ZIP polygons accepted by the 2dsphere index | 0 |  | Index built on raw_nyc_modzcta; ready for point-in-polygon joins. |
| N01 | Inside Airbnb neighbourhoods (MongoDB) | RECOVERABLE | Polygon ring repeats a vertex two steps later (spike); the 2dsphere index rejects it | 23 | City Island, Arverne, Bay Terrace, Bayswater, Bloomfield, Cambria Heights, Canarsie, College Point, Dongan Hills, East Harlem, Eltingville, Far Rockaway, Gowanus, Inwood, Kips Bay, Little Neck, Long Island City, Mariners Harbor, Port Morris, Red Hook, St. Albans, Sunset Park, Throgs Neck | raw_airbnb_neighbourhoods kept as published; clean_airbnb_neighbourhoods drops each spike, and its 2dsphere index builds. |
| L01 | Inside Airbnb listings | RECOVERABLE | Duplicate rows for the same listing in one snapshot | 0 |  | Kept the most recently scraped row per listing and snapshot. |
| L02 | Inside Airbnb listings | RECOVERABLE | Price blank | 70,061 |  | Kept the listing; price_usd is NULL and it is left out of price comparisons. |
| L03 | Inside Airbnb listings | RECOVERABLE | Price present but not a valid amount, or $0 | 0 |  | Text such as "$1,200.00" parsed to 1200.00; invalid or zero amounts set to NULL. |
| L04 | Inside Airbnb listings | RECOVERABLE | minimum_nights not a whole number | 16 | (blank) | minimum_nights and stay_type set to NULL; listing left out of the under-30 / 30+ split. |
| L05 | Inside Airbnb listings | INFO | minimum_nights above 365 | 84 |  | Kept; hosts can set very long minimums. Flagged as outliers for analysis. |
| L06 | Inside Airbnb listings | INFO | License field blank | 111,951 |  | Kept; license_type = 'blank', read as no registration shown on the listing. |
| L07 | Inside Airbnb listings | INFO | License field says Exempt | 11,254 |  | Kept; license_type = 'exempt' (for example hotels and 30+ night stays). |
| L08 | Inside Airbnb listings | RECOVERABLE | License text that is neither an OSE number nor Exempt | 0 |  | Kept as license_type = 'other text'; no registration number extracted. |
| L09 | Inside Airbnb listings | INFO | Latest snapshot: OSE number on the listing is not in the OSE file | 0 |  | Kept; flagged for the compliance analysis in Milestone 3. |
| L10 | Inside Airbnb listings | RECOVERABLE | Schema drift: snapshot without the 5 price_quote_* columns | 36,261 |  | Raw table holds the union of all columns (NULL where a file lacks one); the clean layer does not use price_quote_*. |
| L11 | Inside Airbnb listings | RECOVERABLE | Neighbourhood name not in the neighbourhood list | 0 |  | neighbourhood_name set to NULL; borough is still known. |
| L12 | Inside Airbnb listings | INFO | Coordinates outside the NYC bounding box | 0 |  | Checked every row; any found would be kept and flagged before the spatial join. |
| L13 | Inside Airbnb listings | RECOVERABLE | amenities value is not a JSON array | 0 |  | Listing kept; it gets no rows in clean.listing_amenity. |
| L14 | Inside Airbnb listings | INFO | Distinct amenity names after flattening the JSON arrays | 6,901 |  | Flattened to clean.amenity and clean.listing_amenity; grouping brand variants is planned for Milestone 3. |
| K01 | Inside Airbnb calendar | RECOVERABLE | Rows with unusable listing id or date, or a listing not in listings | 0 |  | Removed from clean.calendar_day (raw keeps them). |
| K02 | Inside Airbnb calendar | RECOVERABLE | available is not t or f | 0 |  | Kept with available = NULL. |
| K03 | Inside Airbnb calendar | INFO | Duplicate (listing, date) pairs | 0 |  | None allowed: the clean table's primary key (listing_id, calendar_date) enforces it. |
| K04 | Inside Airbnb calendar | INFO | Calendar file has no price column |  |  | Prices come from listing snapshots; the calendar is used for availability only. |
| V01 | Inside Airbnb reviews | RECOVERABLE | Blank review comment | 0 |  | Kept; comments = NULL. The review still counts as activity. |
| V02 | Inside Airbnb reviews | RECOVERABLE | Duplicate review id or review of an unknown listing | 0 |  | Removed from clean.review (raw keeps them). |
| V04 | Inside Airbnb reviews | INFO | Review text is only a placeholder such as N/A, None or Nil | 445 |  | Kept as written: they are real reviews. COPY keeps the text; a default pandas read turns N/A, NA, n/a and None into missing values. |
| V03 | Inside Airbnb reviews | INFO | Review dated after the snapshot it came from | 0 |  | Kept; flagged. |
| O01 | NYC OSE registrations | RECOVERABLE | Row holds only a listing reference (no registration number) | 778 |  | Assigned to the registration in the row above (forward fill by sheet order); marked inherited_from_row_above. |
| O02 | NYC OSE registrations | INFO | Registration that names no listing | 922 |  | Kept in clean.ose_registration; it has no row in clean.registered_listing. |
| O03 | NYC OSE registrations | RECOVERABLE | Missing or malformed ZIP on a registration | 0 |  | zip_code = NULL; the registration still counts at borough level. |
| O04 | NYC OSE registrations | RECOVERABLE | Listing reference is not a listing number or room URL | 41 | 1452776261114472838? / 4299267ha / 658883_1 / airbnb.com/h/kaz-ch / https://blossomhousenyc.com/stay/ | listing_ref_id = NULL; this listing cannot be matched to Inside Airbnb. |
| O05 | NYC OSE registrations | INFO | Registration not in Registered status (Expired, Terminated, Revoked) | 403 |  | Kept with its status; questions 1 and 2 count Registered only. |
| O06 | NYC OSE registrations | RECOVERABLE | Expiration date unreadable | 0 |  | expiration_date = NULL. |
| O07 | NYC OSE registrations | INFO | Named listing found in Inside Airbnb (any snapshot) | 2,863 |  | Basis for matching registrations to listings in Milestone 3. |
| O08 | NYC OSE registrations | RECOVERABLE | Borough written in capitals (MANHATTAN) | 3,842 |  | Mapped to the shared borough code (MN, BK, QN, BX, SI). |
| S02 | NYC 311 (MongoDB) | RECOVERABLE | Missing or malformed incident ZIP | 3 |  | incident_zip = NULL; the request can still be placed by coordinates. |
| S03 | NYC 311 (MongoDB) | RECOVERABLE | Incident ZIP not in the NYC ZIP areas | 1,130 | 10105, 10118, 10121, 10166, 11249, 12345 | Kept; flagged. Left out of ZIP-level rates. |
| S04 | NYC 311 (MongoDB) | RECOVERABLE | No coordinates | 445 |  | Kept; counted by ZIP but cannot be placed in a neighbourhood polygon. |
| S05 | NYC 311 (MongoDB) | RECOVERABLE | Borough 'Unspecified' or missing | 6 |  | borough_code = NULL. |
| S06 | NYC 311 (MongoDB) | RECOVERABLE | Closed before it was created | 0 |  | Kept; excluded from any response-time measure. |
| S07 | NYC 311 (MongoDB) | RECOVERABLE | Duplicate unique_key | 0 |  | Kept one row per unique_key. |
| S08 | NYC 311 (MongoDB) | INFO | Distinct field counts across documents (semi-structure) | 11 |  | Stored as documents in MongoDB; flattened to fixed columns with NULL for absent fields. |
| Z01 | Zillow ZORI | RECOVERABLE | NYC ZIP-months without a rent value | 7,455 |  | Left out of the long table; Zillow publishes a ZIP only once it has enough listings. |
| Z02 | Zillow ZORI | RECOVERABLE | ZORI ZIP not in the NYC ZIP areas | 1 | 11249 | Kept; flagged, and left out of ZIP-level joins. |
| Z03 | Zillow ZORI | INFO | Wide file: one column per month | 13,413 |  | Reshaped to one row per ZIP and month (rows shown) for joins and trends. |
| M01 | NYC MODZCTA (MongoDB) | INFO | ZIP codes listed inside the ZIP areas | 215 |  | Split the comma-separated zcta list into clean.zip_code, the bridge every ZIP join uses. |
| M02 | NYC MODZCTA (MongoDB) | RECOVERABLE | ZIP listed in more than one ZIP area | 0 |  | Assigned to the lowest-numbered area. |
