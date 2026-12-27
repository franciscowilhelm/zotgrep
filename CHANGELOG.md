# Changelog

## 3.3.0 - 2026-12-27

### Added

- Search conditions in metadata queries, following Zotero 11's quick search syntax: `by:`, `journal:`, `year:`, `before:`, `after:`, `added:`, `tag:`, `type:`, and others, written-out forms such as `creator is smith`, date and tag-count ranges, and `has doi` / `no tags`. ZotGrep shows how it interpreted them.
- `--saved-search` runs a search saved in Zotero, by name or key, on its own or combined with `--zotero` and the other filters.
- Parentheses in metadata queries, and quoted phrases next to other terms without `AND`.
- "Search help" in the web interface, with examples of what you can enter in the metadata search.
- The web interface shows the progress of a PDF search: the current reference, how many are left, and the matches so far.
- "Paper", a white, high-contrast theme for the web interface. It replaces Solarized.

### Fixed

- Quoted phrases such as `"Journal of Vocational Behavior"` no longer drop items that match on publication title, short title, court, or citation key. Previously only title, creators, and date were checked.
- The Max Results limit is now applied after the tag, item type, and publication title filters and after phrase verification. Previously, filtered-out items could use up the limit and hide matching ones.

### Changed

- Metadata queries that look like a condition, such as `title is everything`, are now read as one. Quote them to search for the text.
- Tag filters and multiple item types are now sent to Zotero instead of being applied only to the returned results.
- Searches with a publication title filter or quoted phrase request all matches from Zotero, so very broad queries can take longer.
- Redesigned the Latte theme, and made highlighted matches and warnings easier to read in Mocha.
- The web interface follows the system's light or dark setting until you choose a theme.
- Updated the Pyzotero minimum and lockfile to 1.18.0.

## 3.2.1 - 2026-09-16

### Fixed

- The CLI no longer ignores `max_results_stage1` and `context_sentence_window` from the config file or the `ZOTERO_MAX_RESULTS` / `ZOTERO_CONTEXT_WINDOW` environment variables. `--max-results` and `--context-window` previously always applied their built-in defaults (100 and 2), overriding saved settings.
- `--context-window 0` is now honored instead of being treated as unset, and `--max-results 0` reports a validation error instead of being silently ignored.

### Documentation

- Updated the tutorial deck for 3.2: Boolean metadata query syntax, incomplete-result warnings, corrected full-text syntax and configuration precedence, and refreshed web UI screenshots.

## 3.2.0 - 2026-09-16

### Added

- Boolean metadata queries with `AND`, `OR`, comma-separated alternatives, and quoted phrases. Results are deduplicated across alternatives; `AND` takes precedence over `OR`.
- Warnings when individual metadata searches reach the result limit, including the effect of client-side publication filtering.

### Fixed

- Read stored PDFs from Zotero's original local file URL instead of following it through HTTP redirect handling. Missing or unreadable attachments now produce visible warnings that results may be incomplete.
- Prevent Unicode paper titles from aborting searches when progress output is redirected through a Windows console encoding.
- Connect to Zotero's local API through IPv4 loopback (`127.0.0.1`) to avoid repeated IPv6 connection failure delays on Windows.
- Preserve implicit word-based AND matching in unquoted metadata alternatives; only quoted multi-word terms require phrase verification.
- Keep asterisks literal during metadata phrase verification instead of interpreting them as full-text wildcards.

### Notes

- Updated the Pyzotero minimum and lockfile to 1.15.1, including its migration to `httpx2`. Zotgrep remains compatible with Python 3.11+ and uses read-only local API access without the new local-write authorization flow.
- The metadata result limit applies to each alternative, so merged Boolean results can exceed it.
- Quoted phrases are verified against title, creator names, and date in Title-Author-Year mode. Everything mode retains all-words matching because indexed content is not included in metadata responses.

## 3.1.2 - 2026-04-10

### Added

- Structured full-text query parsing with support for explicit `AND` / `OR` semantics, quoted phrases, and validation of malformed queries.
- Metadata search filters for publication title, item type, collection, and Zotero tags across the CLI, saved config, output metadata, and web search form.
- `--search-mode {titleCreatorYear,everything}` plus a web `Metadata Search Scope` selector to control Zotero's Stage 1 `qmode` ("Title, Creator, Year" or "Everything").
- Experimental CLI-only `--fulltext-source {pdf,zotero-index}` support for using Zotero's indexed attachment text instead of direct PDF extraction.
- Research notes comparing the `pdf` and `zotero-index` Stage 2 backends for coverage and speed.

### Changed

- Sentence segmentation now uses `pySBD` instead of `nltk` to reduce dependency on a big package for a simple task.
- PDF-vs-index backend behavior is documented more clearly, including the limitations of Zotero-index-based full-text search.
- Test expectations now reflect the intended `qmode` parameter on Zotero metadata searches, and CLI config parsing remains resilient when helper callers provide partial `argparse.Namespace` objects.
- Installation docs now treat PyPI as the primary distribution path, with source/editable installs documented separately for contributors.
- Runtime version display for the CLI and web UI now comes from package metadata instead of duplicated hardcoded strings.

### Internal

- `.gitignore` was updated during this cycle to better exclude generated or local-only files.
- Removed redundant package-level `__version__` and `__author__` constants so `pyproject.toml` remains the single version/authority source.

## 3.0.0 - 2026-04-03

### Added

- A dedicated Flask-based web interface with a separate `General Settings` page, persistent user settings, and export actions for CSV, JSON, and Markdown.
- User config file support via `~/.config/zotgrep/config.json`, plus `--config` and `ZOTGREP_CONFIG_PATH` for custom config locations.
- Focused regression tests for config behavior, search-engine attachment handling, web settings persistence, and richer Markdown output.
- Deferred feature notes for future attachment-selection modes and Zotero `fulltext_item()` support in `suggested_changes.md`.

### Changed

- Full-text attachment handling now supports both linked attachments and Zotero-stored PDFs, including `imported_url` attachments retrieved through `pyzotero`.
- `BASE_ATTACHMENT_PATH` is now optional and only required for linked-file workflows.
- Web search results are grouped by reference, show per-term occurrence summaries, and collapse to the first 10 hits per paper with an expand control.
- Markdown output now summarizes per-reference full-text term counts before numbered occurrence sections.
- Documentation now reflects the config-file workflow, linked-vs-stored attachment behavior, and web UI usage.

### Internal

- Removed tracked Python bytecode caches from the release commit and reinforced cache ignores in `.gitignore`.

## 2.1.0 - 2026-03-23

### Added

- Explicit metadata-only search mode via `--metadata-only` and `--no-fulltext`.
- Default JSON export, with `--json` for custom filenames and `--no-json` to disable it.
- DOI support in result objects and exports.
- Default abstract inclusion, with `--no-abstract` to omit abstracts.
- `suggested_changes.md` to track deferred work such as item-type filtering.

### Changed

- CLI searches with `--zotero` now stay non-interactive unless the user explicitly chooses the interactive workflow.
- Metadata-only searches now stop after Zotero metadata retrieval and do not touch PDFs or attachments.
- Markdown output now uses compact YAML frontmatter and a fuller APA-style reference list to avoid duplicating abstracts and reference metadata.
- CSV output now adapts to metadata-only mode while including DOI and, by default, abstract fields.
- Version metadata has been updated from `2.0.0` to `2.1.0`.

### Notes

- `BASE_ATTACHMENT_PATH` validation is still retained even for metadata-only runs.
