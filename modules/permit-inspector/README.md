# Permit & Inspection Analyzer

Detects anomalies in building permit and inspection data.

## What It Does

1. **Ingests** permit and inspection data from city building departments
2. **Calculates** per-inspector metrics (approval rate, time-to-completion)
3. **Detects** statistical anomalies using z-scores
4. **Flags**: unusual approval rates, fast-tracked permits, repeat applicant patterns, geographic clustering

## Usage

```bash
# Ingest permit data
python permit_analyzer.py ingest --config ../../config/my-city.yaml --file permits.csv

# Run anomaly detection
python permit_analyzer.py analyze --config ../../config/my-city.yaml

# Generate report
python permit_analyzer.py report --config ../../config/my-city.yaml
```

## Data Format

The analyzer accepts CSV files with these columns:

```
permit_id, address, applicant, permit_type, date_submitted, date_approved,
inspector, inspections_count, pass_fail, latitude, longitude
```
