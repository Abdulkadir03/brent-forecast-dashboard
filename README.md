# brent-forecast-dashboard

Forecasting Brent crude with honest uncertainty: a backtested model comparison and scenario dashboard.
Status: Week 1 (ingestion and data audit). See docs/ for methodology and sources.

## Quick start
```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt && pip install -e .
cp .env.example .env                                   # then add your EIA and FRED keys
brentcast verify                                       # confirms every series ID and route
brentcast ingest --source all                          # writes timestamped files to data/raw/
pytest
```
