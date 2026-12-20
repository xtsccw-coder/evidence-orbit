# Public repository boundary

This repository is the public code and method package for **证据轨道 · Evidence Orbit**.

The personal runtime and the public package are separate by design.

## Public package

- Source adapters, RSS catalog and public source configuration
- URL normalization and safety checks
- Event validation and deduplication
- Optional model adapters
- Briefing and static-site rendering
- Schemas, tests, native `.pyw` app, one-click launchers and documentation
- Empty or synthetic runtime data only

## Personal runtime

The personal copy contains the live event database, feed snapshots, logs, checkpoints, private automation, desktop integration and local credentials. Those materials stay outside this repository.

Do not copy the personal runtime database into this package. Do not copy this package back into the personal runtime as a replacement for its state files.

The public package can be run independently after a fresh clone. It starts with an empty state and lets each user collect their own sources.


