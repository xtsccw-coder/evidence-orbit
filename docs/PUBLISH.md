# Publish checklist

The public package has no remote configured and has not been pushed to GitHub. This keeps the final repository name and visibility under your control.

From the package directory, create an empty GitHub repository first, then run:

```bash
git remote add origin https://github.com/<account>/<repository>.git
git push -u origin main
```

Before pushing, check the files that will be uploaded.

```bash
git status --short
git ls-files
python radar_ops.py validate --sync-csv
python build_site.py
python -m unittest discover -s tests -v
```

Recommended repository settings are public visibility, GitHub Actions enabled, and GitHub Pages or another static host pointed at the `site/` directory after running `python build_site.py`.

Do not push the private working repository or copy its runtime `data/`, `briefings/`, `logs/`, `checkpoints/` and local automation files into this package.
