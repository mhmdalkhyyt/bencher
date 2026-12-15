# bencher

An automated service that records how often coding tasks actually complete a project.

## Goal

The main focus is **data gathering**: every coding task (for example a Claude Code session, a PR, or a manual task) gets logged with what was asked, what happened, and whether the project goal was reached. Presentation comes later.

## Planned shape

- **Collector**: hooks or scripts that capture each task automatically and append a record.
- **Storage**: append-only JSON Lines (`.jsonl`), one record per task. JSONL is easy to append to safely, streams well as the file grows, and loads directly into pandas or an HTML table. If the data outgrows flat files, the same records can move into SQLite.
- **Views** (later): an HTML table for quick browsing and a Jupyter notebook for analysis.

## Status

Repository scaffold only. The collector and the record schema are not built yet.
