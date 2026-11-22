# Raw data profile, 2026-11-08 19:31

## Quality flags (log these in your data quality record)

| Severity | Dataset | Issue |
| --- | --- | --- |
| WARN | listings 2026-09-14 | 8 rows with non-numeric minimum_nights |
| WARN | listings 2026-06-14 | 2 rows with non-numeric minimum_nights |
| WARN | listings 2026-03-16 | 6 rows with non-numeric minimum_nights |
| WARN | insideairbnb | column count changes across snapshots {'2026-09-14': 90, '2026-06-14': 90, '2026-03-16': 90, '2025-12-04': 85}; check for schema drift before loading |
| WARN | nyc311 | 18 records without incident_zip and 0 malformed ZIPs |
| INFO | ose | 778 rows have only a listing reference: extra listings of the registration in the row above. Forward-fill the registration columns in the processed layer. |
| INFO | nyc311 | 1,008 records without coordinates (cannot be placed on a map) |

## 1. Integrity against the download manifest

| File | Source | Downloaded (UTC) | MB | Status |
| --- | --- | --- | --- | --- |
| `insideairbnb/2025-12-04/listings.csv.gz` | insideairbnb | 2026-11-08T23:55:46Z | 18.3 | ok |
| `insideairbnb/2026-03-16/listings.csv.gz` | insideairbnb | 2026-11-08T23:55:45Z | 17.6 | ok |
| `insideairbnb/2026-06-14/listings.csv.gz` | insideairbnb | 2026-11-08T23:55:44Z | 15.7 | ok |
| `insideairbnb/2026-09-14/calendar.csv.gz` | insideairbnb | 2026-11-08T23:55:38Z | 25.6 | ok |
| `insideairbnb/2026-09-14/listings.csv.gz` | insideairbnb | 2026-11-08T23:55:37Z | 16.0 | ok |
| `insideairbnb/2026-09-14/neighbourhoods.csv` | insideairbnb | 2026-11-08T23:55:43Z | 0.0 | ok |
| `insideairbnb/2026-09-14/neighbourhoods.geojson` | insideairbnb | 2026-11-08T23:55:43Z | 0.6 | ok |
| `insideairbnb/2026-09-14/reviews.csv.gz` | insideairbnb | 2026-11-08T23:55:43Z | 120.3 | ok |
| `nyc311/complaint_census_2025-07-01_to_2026-11-09.json` | nyc311 | 2026-11-08T23:56:05Z | 0.1 | ok |
| `nyc311/service_requests_2025-07-01_to_2026-11-09.ndjson` | nyc311 | 2026-11-09T00:30:51Z | 951.2 | ok |
| `nyc_zip_boundaries/modzcta.geojson` | modzcta | 2026-11-09T00:03:56Z | 3.2 | ok |
| `ose_registrations/ose-str-registration-dataset-2026-11-02.xlsx` | ose | 2026-11-08T23:55:47Z | 0.4 | ok |
| `zillow_zori/Zip_zori_uc_sfrcondomfr_sm_month.csv` | zillow | 2026-11-09T00:03:57Z | 10.1 | ok |

## 2. Inside Airbnb

**Listings by snapshot** (minimum stay under 30 nights = short stay, covered by Local Law 18)

| Snapshot | Listings | Columns | Short stay | 30+ nights | Reviewed in last 12 months | License blank | License = OSE number | Price unparseable | Outside NYC box |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-09-14 | 29,918 | 90 | 5,771 | 24,139 | 10,673 | 82.9% | 7.5% | 0 | 0 |
| 2026-06-14 | 30,259 | 90 | 5,540 | 24,717 | 10,488 | 82.5% | 7.7% | 0 | 0 |
| 2026-03-16 | 35,979 | 90 | 5,488 | 30,485 | 10,698 | 86.0% | 6.4% | 0 | 0 |
| 2025-12-04 | 36,261 | 85 | 5,248 | 31,013 | 10,816 | 86.1% | 6.4% | 0 | 0 |

License field patterns in 2026-09-14: {'blank': 24791, 'OSE registration number': 2250, 'exempt': 2877}. Most common other values: {}.
Amenities stored as a JSON array in 100.0% of sampled rows (semi-structured column to flatten into a bridge table).

**Calendar 2026-09-14:** 10,920,077 rows, 29,918 listings, dates 2026-09-14 to 2027-09-14, available values {'f': 5268135, 't': 5651942}.

**Reviews 2026-09-14:** 999,099 reviews of 21,804 listings, 2009-05-25 to 2026-09-14, 276 blank comments.

**Neighbourhoods GeoJSON:** 233 features, geometry {'MultiPolygon': 233}, properties ['neighbourhood', 'neighbourhood_group'].

## 3. NYC OSE short-term rental registrations

File `ose-str-registration-dataset-2026-11-02.xlsx`: 4,620 rows, header found on spreadsheet row 2, columns ['Registration Number', 'STRR Status', 'Registration Expiration Date', 'Street Address', 'Unit Number', 'Borough', 'Zip', 'BIN', 'Booking service', 'Listing URL or listing number'].

Status counts: {'Registered': 3439, nan: 778, 'Expired': 250, 'Terminated': 131, 'Revoked': 22}

Booking services: {'Airbnb': 3503, nan: 922, 'Booking.com': 119, 'Expedia/VRBO/Hotels.com/Travelocity': 46, 'Other': 17, 'Misterbandb': 7, 'Lodgify': 4, 'Flipkey/Tripadvisor': 2}

Listing reference: 0 Airbnb room URLs, 3,655 bare numbers, 922 blank, 43 other. Airbnb room ids are the join key to Inside Airbnb `id`.

## 4. NYC 311 service requests (JSON)

File `service_requests_2025-07-01_to_2026-11-09.ndjson`: 573,316 records, created 2025-07-01T00:00:32.000 to 2026-11-07T02:05:22.000.

| Complaint type | Descriptor | Records |
| --- | --- | --- |
| Noise - Residential | Loud Music/Party | 328,689 |
| Noise - Residential | Banging/Pounding | 190,908 |
| Noise - Residential | Loud Talking | 40,988 |
| Noise - Residential | Loud Television | 9,067 |
| Special Projects Inspection Team (SPIT) | Illegal Hotel Rooms In Residential Building | 2,810 |
| Consumer Complaint | Hotel or Motel | 854 |

Semi-structure: 38 distinct field sets across records; fields per record range from 16 to 35. Records carry different optional fields depending on complaint type, which supports storing them as documents in MongoDB before flattening.

## 5. NYC ZIP code boundaries (MODZCTA)

178 ZIP areas, geometry {'MultiPolygon': 178}, properties ['modzcta', 'label', 'zcta', 'pop_est'].

## 6. Zillow Observed Rent Index (ZIP, monthly)

8,340 ZIP codes nationally, 148 in the five NYC counties; months 2015-01-31 to 2026-09-30. Wide format (one column per month): reshape to long format in the processed layer.

NYC ZIPs with no value in 2026-09-30: 0 of 148.

