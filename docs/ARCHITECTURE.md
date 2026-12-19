# Architecture

## Two layers

Global Info Radar is split into a data layer and a presentation layer.

The data layer collects public records, normalizes URLs and dates, stores events, and keeps source health information. The presentation layer turns the state files into Markdown, single-edition HTML and a static portal.

```text
sources/catalog.json + specials/sources.json
        |
        v
specials_ops.py  --->  specials/feeds/
        |
        v
radar_ops.py  --->  data/events.json + data/sources.json
        |
        v
radar_llm_writer.py  --->  briefings/*.md
        |
        v
render_daily.py + build_site.py  --->  site/
```

## Reproducibility boundary

Fetching is network-dependent and may change when a source changes. Validation and rendering are deterministic for the same local input files. The public repository therefore keeps source configuration and processing code, but does not ship the private runtime database.

## Evidence boundary

The collector stores source links and metadata. The language model may propose titles, summaries and groupings. The final report should keep facts, interpretation and uncertainty separate. A single source or an unread abstract must be labeled accordingly.

## Security boundary

All remote URLs pass public-HTTP checks before fetching. File writes stay under the intended repository directory. Local credentials are loaded only from an ignored file or environment variables. The static site never needs a server-side secret.

