"""Series registry: one place that says what we pull, from where, and why.

IDs and EIA routes come from the requirements doc and MUST be verified in
notebook 01 (run `brentcast verify`). `release_lag_note` feeds the as-of alignment later.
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


SERIES: list[Series] = [
    # --- Tier 1: needed for the Week 1 exit criteria ---
    Series("brent_eia", "eia", "RBRTE", "daily", "target", "petroleum/pri/spt"),
    Series("wti_eia", "eia", "RWTC", "daily", "spread feature", "petroleum/pri/spt"),
    Series("brent_fred", "fred", "DCOILBRENTEU", "daily", "cross-check of target"),
    Series("wti_fred", "fred", "DCOILWTICO", "daily", "cross-check of WTI"),
    # --- Tier 2: exogenous drivers ---
    Series("usd_broad", "fred", "DTWEXBGS", "daily", "macro feature",
           release_lag_note="Published with about 1 business day lag; confirm"),
    Series("henry_hub", "fred", "DHHNGSP", "daily", "energy-complex feature"),
    Series("vix", "fred", "VIXCLS", "daily", "risk sentiment (check terms)"),
    Series("indpro", "fred", "INDPRO", "monthly", "demand proxy",
           release_lag_note="About 2 weeks after month end; revised later (see ALFRED vintages)"),
    Series("crude_stocks", "eia", "WCESTUS1", "weekly", "supply-demand feature",
           "petroleum/stoc/wstk",
           "Week ending Friday, released the following Wednesday (~5 days lag)"),
    Series("crude_prod", "eia", "WCRFPUS2", "weekly", "supply feature",
           "petroleum/sum/sndw",
           "Week ending Friday, released the following Wednesday (~5 days lag)"),
]

BY_KEY = {s.key: s for s in SERIES}
