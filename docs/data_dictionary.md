# Data dictionary (draft, Week 1)

Database: `data/processed/brent.duckdb`, rebuilt from raw files with `brentcast build`.
All tables are derived from EIA and FRED data (see sources_and_licences.md) and are not
redistributed raw. `available_date` is the date we ASSUME a value was public (registry `lag_days`);
these lags are assumptions to be confirmed against release calendars.

## Schema `raw`
One table per series key (`raw.brent_eia`, `raw.wti_eia`, `raw.brent_fred`, ...), exactly as downloaded.

| Column | Meaning |
| --- | --- |
| date | Observation date (daily); week-ending Friday (EIA weekly); first day of month (FRED monthly) |
| value | Value in the series' own units. NaN kept here (FRED holiday placeholders) |
| source_file, retrieved_at_utc | Provenance of the raw file |

## Schema `clean`

| Table | Grain | Columns | Notes |
| --- | --- | --- | --- |
| series_long | key x date | key, series_id, source, freq, date, value, available_date | All series, NaN dropped, never filled |
| brent_daily | date | date, brent, available_date | Target. EIA RBRTE, USD per barrel |
| wti_daily | date | date, wti, non_positive_price, available_date | EIA RWTC; negative on 2020-04-20 (-36.98) |
| brent_weekly | week ending Friday | week_ending, mean_price, last_price, n_obs, available_date | Built from observed days; n_obs < 5 in holiday weeks |
| brent_monthly | month | month_start, mean_price, last_price, n_obs, available_date | Built from observed days |
| steo_brent | edition x month | edition, release_date, month_start, brent, is_forecast, horizon_months, available_date | EIA STEO Brent spot average (BREPUUS) per past edition; is_forecast = month >= edition month (assumption); release_date = forecast date printed in the file; available_date = the following Tuesday, when EIA published it |
| brent_xcheck (view) | date | date, eia, fred, diff | Audit only; dates where both sources have a price |

## Schema `features`

| View | Columns | Notes |
| --- | --- | --- |
| brent_returns | date, brent, log_ret, vol_21d, available_date | Daily log return; 21-observation rolling standard deviation |
| brent_wti_spread | date, brent, wti, spread, non_positive_price, available_date | spread = Brent minus WTI; flag around April 2020 |

## Series units and frequency

| Key | Series | Frequency | Units | Assumed lag |
| --- | --- | --- | --- | --- |
| brent_eia | EIA RBRTE | daily | USD per barrel | 1 day |
| wti_eia | EIA RWTC | daily | USD per barrel | 1 day |
| usd_broad | FRED DTWEXBGS | daily | Index Jan 2006 = 100 | 1 day |
| henry_hub | FRED DHHNGSP | daily | USD per million BTU | 1 day |
| vix | FRED VIXCLS | daily | Index | 1 day |
| indpro | FRED INDPRO | monthly | Index 2017 = 100 | 17 days after month end |
| crude_stocks | EIA WCESTUS1 | weekly | thousand barrels (confirm) | 6 days after week ending |
| crude_prod | EIA WCRFPUS2 | weekly | thousand barrels per day (confirm) | 6 days after week ending |
| rig_us_total | Baker Hughes NAM Weekly, US rows summed | weekly (publish date) | rigs | 1 day after publish date |
| rig_us_oil | Baker Hughes, US rows with DrillFor = Oil | weekly (publish date) | rigs | 1 day after publish date |

## Policies
- Target: EIA Brent. FRED Brent is a cross-check only.
- Missing days: not filled. Weekly and monthly values come from observed days and carry n_obs.
- Structural breaks (April 2020, 2022): kept in all data; evaluated by regime later.
- As-of rule: a backtest at origin T may use only rows with available_date <= T (`features/asof.py`).

## Rig count notes
- Source files are long format (one row per county/basin/trajectory/week); weekly totals are sums of US rows.
- Files overlap (2013-Aug 2025 and 2024-2026); the newest registered file wins, differences are reported.
- Pre-2013 weekly US TOTAL comes from the Jan 2000 .xlsb file (sheet 'US L & OS Split by State', TOTAL US column); oil/gas split before 2013 is not loaded.

## Public vs private series
Each series in the registry has a `public` flag. `public.series_long` (a view) holds only series whose
licence allows public display and export. Currently private: `rig_us_total` and `rig_us_oil`
(Baker Hughes terms prohibit redistribution without written consent). The public dashboard and published
exports must read from `public.*`, never from `clean.*`. To make a series public after obtaining
permission, set `public=True` in `ingestion/registry.py` and rebuild.
