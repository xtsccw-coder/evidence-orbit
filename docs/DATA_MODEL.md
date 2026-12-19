# Data model

## Event

The main event record is defined in `schemas/event.schema.json`.

Required fields are:

- `event_id`
- `title`
- `category`
- `region`
- `event_time`
- `event_time_precision`
- `first_discovered_at`
- `last_verified_at`
- `primary_sources`
- `evidence_status`
- `core_facts`
- `uncertainties`
- `shown_to_user`

`core_facts` should contain what the cited sources say. `uncertainties` should contain missing evidence, disputes, or limits of reading depth. Do not hide guesses inside the facts field.

## Source record

A source record keeps the normalized URL, source name, access status, last fetch time and optional failure reason. A failed request is a source-health event, not evidence that the article does not exist.

## Specialist report

Specialist reports add a module ID, report date, highlights, reading depth and a disclaimer. Preprints and metadata-only records must be labeled in the report.
