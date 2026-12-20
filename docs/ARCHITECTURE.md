# Evidence Orbit

The Windows desktop app and optional local web view share scripts/briefing.py. User text is split into search terms and exclusions. Only requested topics go to news search providers. Results are filtered and deduplicated, then rendered into independent local HTML reports. The desktop entry point uses no web server or Python subprocess.

## Advanced source tools

The source distribution also offers separate workflows.

- `radar_ops.py fetch-catalog` reads `sources/catalog.json` and saves RSS snapshots.
- `radar_ops.py fetch-feeds` saves HN, arXiv and GitHub snapshots.
- `specials_ops.py` reads `specials/sources.json` and keeps its snapshots and reports in the specialist workspace.
- `radar_llm_writer.py` can use a configured model to turn supported feeds into event records and briefings. Review model results and citations before sharing.
- `build_site.py` reads the existing event database, source records, checkpoint and archived Markdown editions. It writes portal data under `site/data/`. Fetching a snapshot alone does not create an edition.

## Distribution

The Windows build includes only the desktop reader, interpreter and named resources. The Pages job stages a download page in a separate directory. It does not publish locally generated reports or the archived event database.
