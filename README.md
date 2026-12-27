# ZotGrep - Enhanced Zotero Library and Full-Text PDF Search

ZotGrep searches your Zotero library and the PDFs in it, and shows you every match in context. For instance, a search for `fox` doesn't just tell you which papers mention foxes. It shows you the passage:

> Animals differ in how they deal with obstacles. The quick brown **fox** jumps over the lazy dog. The dog, in turn, rarely responds.

This way, you (and your AI agents) can quickly grasp where search terms appear and how they are used in the literature.

A search has two steps:

1. Find references in your Zotero library, for example by title, author, or tag.
2. Search the PDFs of those references for the terms you are interested in.

Each match comes with its page number and a link that opens the PDF in Zotero at that page.

Credits: ZotGrep builds on the excellent [pyzotero](https://github.com/urschrei/pyzotero) by Stephan Hugel.

Disclaimer: The project includes substantial parts that were vibe-coded using Claude and ChatGPT.

## Features

- **Library search**: Find references by title, author, publication, year, tag, and more, or run a search saved in Zotero.
- **PDF search**: Search the full text of your PDFs, whether they are stored in Zotero or linked from a folder.
- **Matches in context**: See each search term highlighted, with as many sentences around it as you like.
- **Web interface and command line**: Search in your browser, or use the command line for automation and AI agents.
- **Export**: Save results as CSV, Markdown, or JSON.

## Installation

A slide-deck tutorial for installation and usage is also available at: [franciscowilhelm.github.io/zotgrep/](https://franciscowilhelm.github.io/zotgrep/).

### Install from PyPI

For most users, install ZotGrep from PyPI and run it as a CLI tool:

```bash
uv tool install zotgrep
```

Then launch it with:

```bash
zotgrep --help
```

If you want to use ZotGrep as a dependency inside another `uv`-managed project instead of as a global tool:

```bash
uv add zotgrep
```

### Install from a source checkout

If you are developing ZotGrep or want to run the local repository in editable mode:

```bash
git clone https://github.com/franciscowilhelm/zotgrep.git
cd zotgrep
uv venv .venv
source .venv/bin/activate
uv pip install -e .
```

## Usage

### Web Interface

Launch the local web interface with:

```bash
zotgrep --web
```

By default the web UI runs on `http://127.0.0.1:23120`. You can override that with `--port`, for example:

```bash
zotgrep --web --port 23121
```

**Search help** next to the first search field shows what you can enter:

![ZotGrep search page with the search help open, listing example queries and what each one finds](https://raw.githubusercontent.com/franciscowilhelm/zotgrep/main/tutorial/images/search-help.png)

The results show each match in context, with its page number and a link to open it in Zotero:

![ZotGrep search results showing a paper, the number of matches, and a passage with the search term highlighted](https://raw.githubusercontent.com/franciscowilhelm/zotgrep/main/tutorial/images/search-results.png)

ZotGrep supports a user config file for persistent defaults. You can manage the most important settings via the web UI under `General Settings`. Use that page to save defaults such as linked-file paths, result limits, and context-window size. The main search page then uses those saved defaults and keeps only per-search inputs in the form. See `Advanced` for configuring settings via a JSON file.

### Interactive Search via Command Line Interface

You can use ZotGrep via the `zotgrep` shell command or the module interface, which provides an interactive shell:

```bash
zotgrep
```

Equivalent module form:

```bash
python -m zotgrep
```

This will prompt you for:
- Metadata search terms (searches titles, authors, etc.)
- Full-text search terms (comma-separated list)

After displaying results, you'll be offered output format choices:

```
Output options:
1. CSV file (spreadsheet format)
2. Markdown file (research notes format)
3. No file output
Choose output format (1/2/3):
```

### Direct Search via Command Line

You can specify search terms directly via command line arguments for non-interactive use:

```bash
zotgrep --zotero "career engagement"
zotgrep --zotero "career engagement" --fulltext "barriers"
zotgrep --zotero "career engagement" --metadata-only
zotgrep --zotero "career engagement" --no-abstract
zotgrep --zotero "AI ethics" --item-type "journalArticle, bookSection" --tags "privacy, fairness" --tag-match any
zotgrep --zotero "measurement invariance" --collection "Focused Review"
zotgrep --zotero '"career engagement", "career orientation"' --metadata-only
```
- `--zotero` specifies the metadata search string (e.g., title, author, etc.). It supports boolean syntax: comma or `OR` for alternatives, `AND`, and double-quoted phrases for exact phrase matching. For example, `zotgrep --zotero '"career engagement", "career orientation"' --metadata-only` runs one Zotero search per alternative and merges the results.
  - Phrases are verified against the fields that mode searches (title, short title, creator names, publication, date, court, and citation key), but only in the default Title-Author-Year search mode; in Everything mode phrases fall back to "all words present" matching.
  - You can combine them: `burnout AND nurses OR teachers` finds items with both "burnout" and "nurses", and all items with "teachers".
  - Parentheses group parts of a query, and conditions such as `by:smith` or `year:2018` search one field. See [Search conditions](#search-conditions).
  - `*` wildcards are not supported in metadata queries (they work only in `--fulltext` queries); `*` is passed to Zotero unchanged and matches literally.
  - Plain words are passed verbatim to Zotero quick search, where space-separated words are implicitly ANDed as word matches (not phrases).
  - Unquoted words within boolean alternatives are also implicitly ANDed: `career engagement OR motivation` does not require the phrase "career engagement". The Max Results limit applies to each alternative, so the merged result count can exceed it.
- `--fulltext` optionally specifies the full-text search terms (comma-separated).
- `--metadata-only` / `--no-fulltext` runs only the metadata search and skips PDF/full-text processing.
- abstracts are included by default; `--no-abstract` omits them.
- `--publication` / `--publication-title` filters results by publication title (comma-separated for multiple). ZotGrep applies this filter itself, before the Max Results limit.
- `--item-type` / `--itemtype` filters by Zotero item type (comma-separated for multiple).
- `--collection` filters by a Zotero collection key or exact collection name.
- `--saved-search` runs a search saved in Zotero, by exact name or key. See [Saved searches](#saved-searches).
- `--tag` / `--tags` filters by Zotero tag (comma-separated for multiple).
- `--tag-match {all,any}` controls whether all supplied tags are required or any single tag is enough.

This allows for scripting and automation without interactive prompts. All other output and configuration options remain available.

Example with output:
```bash
zotgrep --zotero "AI ethics" --fulltext "privacy, fairness" --csv results.csv
```

Example with publication filter (list via comma-separated values):
```bash
zotgrep --zotero "AI ethics" --fulltext "privacy, fairness" --publication "Nature, Science"
```

Example with metadata filters:
```bash
zotgrep --zotero "AI ethics" --fulltext "privacy, fairness" --item-type "journalArticle" --collection "Focused Review" --tags "privacy, fairness" --tag-match all
```

#### Search conditions

Metadata queries accept much of the search syntax introduced in Zotero 11's quick search bar. Zotero does not offer it through its API (as of Dec 2026), so ZotGrep interprets it itself, and it also works with older Zotero versions.

```bash
zotgrep --zotero 'crispr by:smith after:2020 tag:"to read"' --metadata-only
zotgrep --zotero 'creator is smith and (tag is methods or review)' --metadata-only
```

| Field | Short form | Written out |
|---|---|---|
| Creator | `by:smith`, `author:smith`, `editor:smith` | `creator is not smith` |
| Title | `title:career` | `title begins with career` |
| Publication | `journal:science`, `in:science` | `publication contains science` |
| Date | `year:2018`, `year:1970-2000`, `before:2020`, `after:2020-05` | `date between 2020-01 and 2020-06`, `date in the last 2 years` |
| Added, modified | `added:2024-02`, `modified:2024` | `added between 2024-02 and 2024-06` |
| Tag | `tag:"to read"` (exact), `no tags` | `tag contains read`, `number of tags between 2 and 5` |
| Item type | `type:book`, `type:journal article` | `item type is not book` |
| Other | `doi:`, `isbn:`, `url:`, `abstract:`, `language:`, `has doi`, `no abstract` | `language is en` |

- Text conditions ignore case and accents. `creator is smith` matches any creator whose name contains "smith".
- After a condition, `or` and commas can list more values: `tag:methods or review`.
- `after:` and `since:` exclude the date itself: `after:2020` starts in 2021. Dates are written as `2020`, `2020-05`, or `2020-05-31`.
- ZotGrep prints how it interpreted the conditions. Quote text that should not be read as a condition, such as `"title is everything"`.
- Conditions on annotations, notes, attachments, and collections are not supported. Use `--collection` for collections.
- Conditions without any words to search for, such as `after:2020` alone, read the whole library and can take a while.

#### Saved searches

`--saved-search` runs a search you saved in Zotero, so you can use any condition Zotero offers, including those on notes and annotations:

```bash
zotgrep --saved-search "To review" --metadata-only
zotgrep --saved-search "To review" --zotero "career after:2020" --fulltext "burnout"
```

- `--zotero` is optional here and searches within the saved search's results. All other filters also apply.
- If the saved search targets notes, attachments, or annotations, ZotGrep returns the items they belong to. It does not do so for searches that exclude something, such as "Tag is not X", because these also match unrelated attachments. In Zotero 11, you can set such a search to return items.

### Output Format Options

Use CSV for spreadsheets and data analysis, Markdown for reading and note-taking apps such as Obsidian, and JSON for scripts and AI agents.

#### CSV Export
Save results to CSV format for data analysis and spreadsheet applications:

```bash
# Save to specific CSV file
zotgrep --csv results.csv

# Save to CSV only (no console output)
zotgrep --csv results.csv --csv-only
```

#### Markdown Export
Save results to Markdown format for research notes and documentation:

```bash
# Save to specific Markdown file
zotgrep --md results.md
zotgrep --markdown results.md

# Save to Markdown only (no console output)
zotgrep --md results.md --md-only
zotgrep --markdown results.md --markdown-only
```

#### JSON Export
Structured JSON output is saved by default unless `--no-json` is used. You can also specify a filename explicitly:

```bash
zotgrep --zotero "career engagement" --json results.json
zotgrep --zotero "career engagement" --no-json
```

JSON and Markdown frontmatter both record the applied metadata filters inside `search_details.metadata_filters`.

#### Interactive Output Choice

When no output format is specified, the script offers an interactive menu to choose between CSV, Markdown, or no file output.

## Output Formats

### CSV Output Format

The CSV file includes the following columns for structured data analysis:

| Column | Description |
|--------|-------------|
| `reference_title` | Title of the reference |
| `authors` | Author names (Last, First; format) |
| `publication_year` | Publication year |
| `publication_title` | Journal or publication title |
| `doi` | DOI when available |
| `reference_key` | Zotero item key |
| `abstract` | Abstract text unless `--no-abstract` is requested |
| `pdf_filename` | PDF file name |
| `pdf_key` | PDF attachment key |
| `page_number` | Page where term was found |
| `search_term_found` | The specific search term that matched |
| `context` | Text context around the found term |
| `zotero_item_url` | URL to open item in Zotero |
| `zotero_pdf_url` | URL to open specific PDF page in Zotero |
| `search_timestamp` | When the search was performed |

Notes:
- Metadata-only runs include only reference-level columns.
- Full-text columns such as `pdf_filename`, `page_number`, `search_term_found`, `context`, and `zotero_pdf_url` are included only when full-text hits exist.
- The `abstract` column is omitted when `--no-abstract` is used.
- CSV uses plain `context`; the Markdown-only highlighted variant is not written to CSV.

### Markdown Output Format

The Markdown output is designed for research note-taking and literature review workflows, and is structured as follows:

- **YAML Frontmatter Block**: At the top, a compact YAML block stores the format version, `search_details`, and a `summary`.
- **Search Summary and Reference List**: A summary of the search and a numbered reference list for all papers.
- **Abstracts Section**: By default, a separate abstracts section appears after the reference list unless `--no-abstract` is supplied.
- **Detailed Findings Section**:
  - In full-text mode, each paper includes metadata, a per-term occurrence summary, and numbered annotation excerpts with Zotero PDF links.
  - In metadata-only mode, the file still includes the reference list and abstracts, but the detailed findings section states that no annotation-level findings were generated.
- **Detailed Paper Sections in Full-Text Mode**: For each paper:
  - The paper title as a heading.
  - Metadata bullets: authors, year, publication, DOI, citekey, and a direct Zotero link.
  - A `Term Summary` subheading with occurrence counts per search term.
  - An `Annotations` subheading with numbered occurrences and page-specific Zotero links.
  - A horizontal rule (`---`) separates each paper section.

This format is compatible with note-taking applications like Obsidian and supports direct navigation to Zotero items and PDF pages.

#### Example Markdown Structure:
```markdown
---
zotgrep-results/v1:
  search_details:
    zotero_query: bifactor
    full_text_query:
    - psycho
    search_mode: fulltext
    search_timestamp: '2025-06-08 17:15:00'
    context_window: 2
  summary:
    total_papers_found: 3
    total_annotations_found: 17
---

# ZotGrep Results

## Search Summary

- **Search Date:** 2025-06-08 17:15:00
- **Zotero Library Query:** `bifactor`
- **Full-Text Query:** `psycho`
- **Results:** Found **17** annotations across **3** papers.

### Reference List

1. Neufeld, S., St Clair, M., Brodbeck, J., Wilkinson, P., Goodyer, I., & Jones, P. (2024). *Measurement Invariance in Longitudinal Bifactor Models: Review and Application Based on the p Factor*.
2. Bornovalova, M., Choate, A., Fatimah, H., Petersen, K., & Wiernik, B. (2020). *Appropriate Use of Bifactor Analysis in Psychopathology Research: Appreciating Benefits and Limitations*.
3. Watts, A., Poore, H., & Waldman, I. (2019). *Riskier Tests of the Validity of the Bifactor Model of Psychopathology*.

---

## Detailed Findings

### Measurement Invariance in Longitudinal Bifactor Models: Review and Application Based on the p Factor

- **Authors**: Neufeld, Sharon A. S.; St Clair, Michelle; Brodbeck, Jeannette; Wilkinson, Paul O.; Goodyer, Ian M.; Jones, Peter B.
- **Year**: 2024
- **Publication**: Psychological Assessment
- **DOI**: https://doi.org/10.1037/pas0000564
- **Citekey**: `73ZD2D7S`
- **Zotero Link**: [Open Item in Zotero](zotero://select/library/items/73ZD2D7S)

#### Term Summary

- `psycho`: 2 occurrences

#### Annotations

##### Occurrence #1, Page 8

> Thus far we have reviewed the importance of establishing longitudinal MI in bifactor models, provided guidance on MI cut-offs to employ when ordered-categorical indicators are utilized, and outlined estimator choices and missing data considerations. ...
> - Highlight on [Page 8](zotero://open-pdf/library/items/KGDL8AWR?page=8)

##### Occurrence #2, Page 18

> Psychological Assessment, 30(9), 1174–1185. https://doi.org/10.1037/pas0000564 ...
> - Highlight on [Page 18](zotero://open-pdf/library/items/KGDL8AWR?page=18)

---

# ... Additional paper sections follow the same structure ...
```

## Quick Start Examples

### Example 1: Basic Search with Interactive Output Choice
```bash
zotgrep
# Enter search terms when prompted
# Choose output format from the interactive menu
```

### Example 2: Direct Search via Command Line (Non-Interactive)
```bash
zotgrep --zotero "deep learning" --fulltext "convolution, neural network"
# Runs search directly with specified terms, no prompts
```

### Example 3: Direct CSV Export
```bash
zotgrep --zotero "AI ethics" --fulltext "privacy, fairness" --csv my_research_results.csv
# Results saved to CSV for data analysis
```

### Example 4: Direct Markdown Export for Note-Taking
```bash
zotgrep --zotero "literature review" --fulltext "systematic, meta-analysis" --md literature_review.md
# Results saved to Markdown for research notes
```

### Example 5: Silent Export (No Console Output)
```bash
zotgrep --zotero "machine learning" --fulltext "algorithm, bias" --markdown research_notes.md --markdown-only
# Only creates the Markdown file, no console output
```

### Open Item in Zotero
```
zotero://select/library/items/ITEM_KEY
```

### Open PDF at Specific Page
```
zotero://open-pdf/library/items/PDF_KEY?page=PAGE_NUMBER
```

These URLs can be clicked in spreadsheet applications or used programmatically to jump directly to relevant content in your Zotero library.

## Example Output

### Console Output
```
Reference: Machine Learning in Healthcare (Key: SMITH2023)
  Authors: Smith, John; Doe, Jane
  Year: 2023
  PDF: smith_2023_ml_healthcare.pdf
  Found 'algorithm' on Page: 15
  Context: ...The machine learning ***algorithm*** demonstrated significant improvements...
  Zotero PDF URL: zotero://open-pdf/library/items/PDF123?page=15
```

### CSV Output

The same information is saved in structured CSV format for further analysis, reporting, or integration with other tools.

### Markdown Output

Results are organized by paper with YAML frontmatter and annotations sections, perfect for research note-taking and literature review workflows.

## Command Line Arguments

### Output Options

- `--json FILENAME`: Save results to specified JSON file
- `--no-json`: Disable the default JSON export
- `--csv FILENAME`: Save results to specified CSV file
- `--csv-only`: Only save to CSV, suppress console output
- `--md FILENAME` or `--markdown FILENAME`: Save results to specified Markdown file
- `--md-only` or `--markdown-only`: Only save to Markdown, suppress console output

### Search Term Options

See [Direct Search via Command Line](#direct-search-via-command-line) for details and examples.

- `--zotero "SEARCH TERMS"`: Search Zotero metadata, optionally with [search conditions](#search-conditions)
- `--saved-search "NAME"`: Run a [search saved in Zotero](#saved-searches), by exact name or key
- `--fulltext "TERM1, TERM2"`: Search the PDFs of the references found
- `--metadata-only` or `--no-fulltext`: Skip the PDF search
- `--no-abstract`: Leave abstracts out of the output
- `--publication "TITLE1, TITLE2"` or `--publication-title`: Filter by publication title
- `--item-type "TYPE1, TYPE2"` or `--itemtype`: Filter by Zotero item type, such as `journalArticle`
- `--collection "COLLECTION"`: Filter by collection key or exact name
- `--tag "TAG1, TAG2"` or `--tags`: Filter by Zotero tags
- `--tag-match {all,any}`: Require all of the tags, or at least one

### Other Options

- `--config CONFIG`: Path to configuration file (JSON format)
- `--base-path PATH`: Override base attachment path
- `--max-results N`: Maximum results per metadata search alternative, counted after all filters (default: config file, `ZOTERO_MAX_RESULTS`, or 100)
- `--context-window N`: Context sentence window size (default: config file, `ZOTERO_CONTEXT_WINDOW`, or 2). A window of 2 means 2 sentences before and after the keyword is found will be returned. Larger window sizes will return more sentences. Sentence splitting uses the Zotero item language when available, with a built-in fallback if no language-aware tokenizer is available at runtime.
- `--port PORT`: Port for the local web interface when using `--web` (default: 23120)
- `--version`: Show version information
- `--help`: Show help message

### Environment Variables

- `ZOTGREP_CONFIG_PATH`: Use a custom user config file path
- `ZOTERO_BASE_ATTACHMENT_PATH`: Base directory for linked-file attachments
- `ZOTERO_PUBLICATION_TITLE_FILTER`: Filter results by publication title (comma-separated list). Example: `Nature, Science`
- `ZOTERO_ITEM_TYPE_FILTER`: Filter by Zotero item type (comma-separated list). Example: `journalArticle, book`
- `ZOTERO_COLLECTION_FILTER`: Filter by Zotero collection key or exact collection name
- `ZOTERO_TAG_FILTER`: Filter by Zotero tags (comma-separated list). Example: `privacy, fairness`
- `ZOTERO_TAG_MATCH_MODE`: Control multi-tag matching with `all` or `any`


## Use Cases

ZotGrep shows your search terms in context: the sentences around each match, along with the paper and page they come from. This helps you, or an AI agent working for you, to quickly see:

- where a term comes up in your library, and how different authors use it
- which references are worth a closer look

## Troubleshooting

- **ZotGrep cannot connect to Zotero**: Make sure Zotero is running on the same computer. In Zotero's settings, under Advanced, "Allow other applications on this computer to communicate with Zotero" must be turned on.
- **A PDF is not found**: For linked files, check that the base attachment path is correct (`--base-path`, `ZOTERO_BASE_ATTACHMENT_PATH`, or the web interface's General Settings). For files stored in Zotero, check that the PDF opens in Zotero.
- **No results**: Try fewer or broader terms, and run the search with `--metadata-only` first to see which references it finds. Scanned PDFs without a text layer cannot be searched.
- **Fewer results than expected**: ZotGrep warns you when a search reaches the result limit. Raise it with `--max-results`.

## Advanced 

### Modifying settings via JSON file

Additional to configuring basic settings via the Web UI, settings can be modified in these ways:

- manually by creating that JSON file
- by pointing to another file with `--config PATH` or `ZOTGREP_CONFIG_PATH`

The recommended file path is:

```bash
~/.config/zotgrep/config.json
```

Typical persistent settings include:

```json
{
  "zotero_user_id": "0",
  "zotero_api_key": "local",
  "library_type": "user",
  "base_attachment_path": "/path/to/your/linked/pdfs",
  "max_results_stage1": 100,
  "context_sentence_window": 2,
  "item_type_filter": ["journalArticle"],
  "collection_filter": "Focused Review",
  "tag_filter": ["privacy", "fairness"],
  "tag_match_mode": "all"
}
```

If you use only Zotero-stored files, leave `base_attachment_path` empty.

Environment variables override config-file values at runtime. The most relevant ones are:

```bash
export ZOTERO_BASE_ATTACHMENT_PATH='/path/to/your/zotero/attachments'
export ZOTGREP_CONFIG_PATH='/path/to/custom/config.json'
export ZOTERO_ITEM_TYPE_FILTER='journalArticle,book'
export ZOTERO_COLLECTION_FILTER='Focused Review'
export ZOTERO_TAG_FILTER='privacy,fairness'
export ZOTERO_TAG_MATCH_MODE='any'
```

### Full-text backend comparison: pypdfium2 vs. Zotero index (xpdf)

ZotGrep offers two Stage 2 full-text backends, selectable with `--fulltext-source` (only in the CLI, the web interface always uses `pdf`):

- **`pdf`** (default) — ZotGrep downloads each PDF attachment and extracts text with **pypdfium2**. Provides page-level results and context windows.
- **`zotero-index`** (experimental) — ZotGrep queries the **full-text index that Zotero itself maintains** (built internally using xpdf). No download is required, but page-level information is unavailable and not all attachments may be indexed.

The table below shows results across five searches against the same Zotero library (`--zotero proactiv`, metadata search mode: `titleCreatorYear`). *Hits* = total annotation matches returned (context windows, not unique papers).

| Full-text query | pypdfium2 hits | Zotero index hits | Hit Δ | pypdfium2 time | Zotero index time | Speed Δ |
|---|---:|---:|---:|---:|---:|---:|
| `diary` | 104 | 86 | **+18** | 7.9 s | 11.1 s | **−3.2 s** |
| `daily` | 352 | 333 | **+19** | 9.2 s | 19.1 s | **−9.9 s** |
| `barriers` | 81 | 60 | **+21** | 7.6 s | 12.7 s | **−5.2 s** |
| `cross-lagged` | 27 | 27 | 0 | 7.1 s | 10.2 s | **−3.1 s** |
| `time perspective` | 42 | 27 | **+15** | 7.0 s | 7.9 s | **−0.8 s** |
| **Total** | **606** | **533** | **+73** | **38.8 s** | **61.0 s** | **−22.2 s** |

**Takeaways:**

- pypdfium2 found 12–37% more hits per query in four out of five cases, likely because Zotero's index does not cover all pages or all attachments or misses hits due to poorer PDF processing.
- pypdfium2 was faster in every query, and significantly so for high-hit queries (`daily`: 2× faster). The overhead of downloading and parsing PDFs is more than offset by avoiding sequential index API calls.

Use `zotero-index` only if you cannot access the PDF files directly. For all other cases the default `pdf` backend gives better coverage and lower latency.

### Testing

Run the test suite with:

```bash
uv run --group test python -m pytest
```

The tests do not need a running Zotero.

## License

This project is open source published, like Zotero itself, under a GPL license. Please refer to the license file for details.

## Acknowledgments

ZotGrep depends on several upstream open-source projects. In particular:

- [pyzotero](https://github.com/urschrei/pyzotero) for Zotero API access
- [Flask](https://github.com/pallets/flask) for the local web interface
- [pypdfium2](https://github.com/pypdfium2-team/pypdfium2) and [PDFium](https://pdfium.googlesource.com/pdfium/) for PDF text extraction
- [pySBD](https://github.com/nipunsadvilkar/pySBD) for sentence boundary detection
- [PyYAML](https://github.com/yaml/pyyaml) for YAML serialization in Markdown exports

See [`NOTICE`](NOTICE) for license attributions and upstream license links.

## Contributing

Contributions are welcome! Please feel free to submit issues, feature requests, or pull requests.
