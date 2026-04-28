# Financial Disclosure Analyzer

Cross-references public financial disclosures (Form 700, campaign finance reports)
with policy votes and contract awards to detect potential conflicts of interest.

## What It Does

1. **Parses** Form 700 (CA Statement of Economic Interests) filings
2. **Extracts** income sources, investments, real property, and gifts
3. **Cross-references** against votes on contracts, land use, and policy
4. **Flags** potential conflicts: official votes on matter involving disclosed financial interest

## Legal Basis

California's Political Reform Act (Gov. Code § 81000+) requires officials to file
Form 700 disclosures. These are public records. Cross-referencing them with votes
is exactly what they were designed to enable.

## Usage

```bash
# Analyze disclosures against votes
python disclosure_analyzer.py analyze --config ../../config/my-city.yaml

# Check for gift limit violations
python disclosure_analyzer.py gifts --config ../../config/my-city.yaml
```
