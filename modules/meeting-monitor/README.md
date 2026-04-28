# Meeting Monitor

Ingests public meeting transcripts, extracts voting records, and flags anomalies.

## What It Does

1. **Ingests** agendas, minutes, and video transcripts from city council, planning commission, school board
2. **Extracts** structured voting records (who voted how on what)
3. **Flags** patterns: rubber-stamping (>90% unanimous), missing votes on controversial items, late-night votes
4. **Cross-references** votes with financial disclosures and campaign donors

## Data Sources

- City websites (agenda PDFs, minutes PDFs)
- YouTube recordings (auto-transcribed)
- Granicus / Legistar platforms (many cities use these)

## Usage

```bash
# Ingest latest meeting transcripts
python meeting_monitor.py ingest --config ../../config/my-city.yaml

# Analyze voting patterns
python meeting_monitor.py analyze --config ../../config/my-city.yaml

# Generate report
python meeting_monitor.py report --config ../../config/my-city.yaml
```
