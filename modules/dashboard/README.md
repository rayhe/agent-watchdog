# Dashboard

Static public dashboard for transparency reports. Generates HTML from analysis data.
Designed for GitHub Pages deployment.

## Design Principles

1. **No editorializing.** Present data and sources only.
2. **Always link sources.** Every claim traces to a public document.
3. **Corrections log.** Maintain a public log of any corrections made.
4. **Mobile-friendly.** Responsive design, works on phones.

## Usage

```bash
# Generate dashboard
python generate.py --config ../../config/my-city.yaml --output docs/

# Serve locally for preview
python -m http.server 8000 --directory docs/
```

## Deployment

Push the `docs/` directory to GitHub Pages:

```bash
# In your repo settings, set GitHub Pages source to "docs/" folder
git add docs/
git commit -m "Update dashboard"
git push
```
