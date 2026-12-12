"""Series registry: one place that says what we pull, from where, and why.

IDs and EIA routes were verified on 2026-12-09 (`brentcast verify`).

`lag_days` is the ASSUMED publication delay used for as-of alignment:
  daily   -> days after the observation date
  weekly  -> days after the week-ending date (Friday). EIA publishes Wednesday (+5); we use +6 as a buffer
  monthly -> days after the END of the reference month
Confirm each against the provider's release calendar and edit here; everything downstream follows.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Series:
    key: str            # our internal name
    source: str         # "eia" or "fred"
    series_id: str
    freq: str           # daily | weekly | monthly
    role: str
    route: str = ""     # EIA API v2 route (EIA only)
    release_lag_note: str = ""
    lag_days: int = 1
    public: bool = True   # False = local modelling only; excluded from the public dashboard and exports


SERIES: list[Series] = [
    Series("brent_eia", "eia", "RBRTE", "daily", "target", "petroleum/pri/spt",
           "Assumed 1 day; EIA spot prices post with a short delay", lag_days=1),
    Series("wti_eia", "eia", "RWTC", "daily", "spread feature", "petroleum/pri/spt",
           "Assumed 1 day", lag_days=1),
    Series("brent_fred", "fred", "DCOILBRENTEU", "daily", "cross-check of target",
           release_lag_note="Mirror of EIA; assumed 1 day", lag_days=1),
    Series("wti_fred", "fred", "DCOILWTICO", "daily", "cross-check of WTI",
           release_lag_note="Mirror of EIA; assumed 1 day", lag_days=1),
    Series("usd_broad", "fred", "DTWEXBGS", "daily", "macro feature",
           release_lag_note="Assumed 1 business day; confirm on H.10 release schedule", lag_days=1),
    Series("henry_hub", "fred", "DHHNGSP", "daily", "energy-complex feature",
           release_lag_note="Assumed 1 day", lag_days=1),
    Series("vix", "fred", "VIXCLS", "daily", "risk sentiment",
           release_lag_note="Assumed 1 day", lag_days=1),
    Series("indpro", "fred", "INDPRO", "monthly", "demand proxy",
           release_lag_note="About 2 weeks after month end (assumed 17 days); revised later, "
                            "so ALFRED vintages would be the rigorous source", lag_days=17),
    Series("crude_stocks", "eia", "WCESTUS1", "weekly", "supply-demand feature",
           "petroleum/stoc/wstk",
           "Week ending Friday, released the following Wednesday (+5); +6 used as a buffer",
           lag_days=6),
    Series("crude_prod", "eia", "WCRFPUS2", "weekly", "supply feature",
           "petroleum/sum/sndw",
           "Week ending Friday, released the following Wednesday (+5); +6 used as a buffer",
           lag_days=6),
    # Manual downloads (Baker Hughes). Parsed by ingestion/rigcount.py after `brentcast register`.
    Series("rig_us_total", "manual", "US_TOTAL", "weekly", "supply-response feature",
           release_lag_note="Published Fridays ~1pm ET on the publish date (some holiday weeks differ); "
                            "date column IS the publish date; +1 day buffer", lag_days=1,
           public=False),   # Baker Hughes terms: no redistribution without written consent
    Series("rig_us_oil", "manual", "US_OIL", "weekly", "supply-response feature (oil rigs)",
           release_lag_note="As rig_us_total", lag_days=1, public=False),
]

BY_KEY = {s.key: s for s in SERIES}


def public_keys() -> list[str]:
    """Series that may appear in the public dashboard and published exports."""
    return [s.key for s in SERIES if s.public]


def private_keys() -> list[str]:
    return [s.key for s in SERIES if not s.public]
