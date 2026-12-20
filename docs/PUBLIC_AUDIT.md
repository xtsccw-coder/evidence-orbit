# Public release audit

Audit target `global-info-radar-open`.

## Included checks

- Python modules compile on the local Python 3.12 runtime
- Empty public state passes `radar_ops.py validate --sync-csv`
- `build_site.py` generates `site/data/site_data.json` and `site/data/site_data.js`
- The generated site returns HTTP 200 from a local static server
- Inspect staged files and author metadata for personal identifiers before publishing
- `llm_config.local.json` is ignored by Git
- The archive excludes the Git history and Python bytecode caches

## Deliberate exclusions

The private desktop integrations, Antigravity integrations, private automation prompts, runtime logs, feed caches and historical event database are not included. They remain in the private working tree.

The public package also does not claim ownership of third-party articles, papers, images, trademarks or source data. It provides processing code, source configuration and links.

## Limits

This audit checks packaging, code startup and privacy markers. It does not independently fact-check every item returned by an external source or language model.

