# FOIA Engine

Automated generation, submission, and tracking of public records requests under federal FOIA and state equivalents.

## What It Does

1. **Generates legally compliant requests** using state-specific templates with proper statutory citations
2. **Tracks response deadlines** and auto-flags overdue requests
3. **Escalates** when agencies miss deadlines (reminder, appeal, complaint)
4. **Logs everything** for the public dashboard

## Supported States

- California (Public Records Act, Gov. Code § 7920-7931)
- Federal (FOIA, 5 U.S.C. § 552)
- More coming -- PRs welcome

## Usage

```bash
# Generate a request
python foia_tracker.py generate --config ../../config/my-city.yaml --category contracts_over_threshold

# Check status of all open requests
python foia_tracker.py status --config ../../config/my-city.yaml

# Escalate overdue requests
python foia_tracker.py escalate --config ../../config/my-city.yaml
```

## Adding State Templates

Create a new file in `templates/` named `{state}.md`. Follow the format in `template-base.md`. Key requirements:

1. Cite the correct statute
2. Include the correct response deadline
3. Include fee waiver language
4. Include appeal/escalation language
