# Brainstorm: etl

Source: `runs/etl/idea.md`. The skill name `etl` was chosen by the user.

## 1. Job to be done

Hand over a dataset in whatever form it is in (API endpoint, file, or paste) and, with one call and no setup, get a trustworthy short read on what it says: the main facts, any trends, and any outliers worth worrying about.

What the wording implies:
- "Entire ETL pipeline automatically": extract, clean and load happen without the user steering each step.
- "Dataset of any sorts": the schema is unknown in advance, so column roles must be inferred.
- "Instantly": a short answer first, with few or no questions beforehand.
- "Worrisome outliers that may be important": ranking and judgment, not a dump of every flagged row.
- "If any": "nothing notable" is a valid result.

"Load" is the least defined part. It could mean a cleaned file, a local database table, or only an in-memory table for analysis.

## 2. Candidate directions

### Direction A: Pure instructions

SKILL.md describes the stages, the checks and the report format. Claude writes throwaway code for each dataset.

- **Pros:** adapts to odd shapes (nested JSON, messy pastes, unusual auth or pagination); nothing to maintain; analysis can fit the domain.
- **Cons:** results vary between runs; code is rewritten each time, so it is slower and uses more tokens; checks can be skipped silently; Claude may eyeball small pastes and state wrong numbers; hard to test.
- **Complexity:** low to build, high variance in use.

### Direction B: Instructions plus a bundled script

A Python script handles fetch/parse, type inference, cleaning, profiling, trend tests and outlier detection. It writes cleaned data plus a structured findings file. Claude runs it, then interprets and ranks the findings.

- **Pros:** repeatable, computed numbers; one command, so closest to "at just the call of the skill"; testable with fixtures; large data stays out of the context window; cleaning can be logged consistently. pandas and numpy are already installed.
- **Cons:** "any sort" of input will eventually break a fixed parser, so a fallback is needed; generic statistics can miss domain meaning; ties the skill to pandas behavior on this machine; more code to maintain.
- **Complexity:** medium to high.
- **Variants:** one end-to-end script, or separate extract / profile scripts so Claude can replace just the extract step for unusual sources.

### Direction C: Reference-heavy playbook

A short SKILL.md routes to reference files by source type (REST API, CSV/Excel, JSON, paste, SQL) and data shape (time series, categorical, transactional, geographic). Claude reads only what applies and writes the code, optionally from snippets.

- **Pros:** deepest guidance per data type; easy to extend; better method choice, such as seasonal versus non-seasonal outliers.
- **Cons:** more reading before any answer, which works against "instantly"; misrouting applies the wrong playbook; mixed data fits several playbooks; numbers still come from fresh code; much content to write and keep consistent.
- **Complexity:** medium to build, medium to high to maintain.

### Cross-cutting choices

| Choice | Options | Tension |
|---|---|---|
| Output | chat summary / Markdown file / HTML with charts / combination | speed versus something to keep |
| Load target | cleaned CSV / SQLite / Parquet / none | simplicity versus reuse; SQLite ships with Python, Parquet needs an extra engine |
| Dependencies | standard library / installed pandas and numpy / additional installs | portability versus capability |
| Excel | ask to install openpyxl / ask for a CSV export / read the XLSX zip and XML directly | openpyxl is missing, so pandas cannot read .xlsx as is |
| Autonomy | never ask / ask only when blocked / confirm schema | speed versus wrong assumptions |
| Repeat runs | one-off / compare with previous snapshot | simplicity versus seeing change over time |

## 3. Trigger phrases

### Should trigger

1. "/etl https://api.example.com/v1/orders"
2. "Here's a CSV, what's going on in this data?"
3. "Pull this API endpoint and tell me if anything looks off"
4. "I pasted a table below, give me a quick snapshot with trends and outliers"
5. "Profile sales_2026.xlsx and flag anything worrying"
6. "Clean this JSON dump up and summarize what it says"
7. "ETL this dataset and give me the highlights"
8. "Any weird outliers in this file?"
9. "Got this export from our billing system, can you make sense of it?"
10. "Fetch the last 90 days from this endpoint, clean it and show me the trends"

### Near-misses that should not trigger

1. "Build me an Airflow DAG that loads Postgres into Snowflake nightly" (building production pipeline infrastructure)
2. "Why does my pandas merge return duplicate rows?" (debugging code)
3. "Train a model to predict churn from this CSV" (predictive modeling)
4. "Convert this CSV to JSON" (format conversion only)
5. "What's the difference between ETL and ELT?" (conceptual question)

The name `etl` is a common term, so near-misses 1 and 5 are a real false-trigger risk. The description has to carry the distinction: run it on a dataset now, not build or explain a pipeline.

Ambiguous boundary: "make a chart of column X from this file" supplies a dataset but asks for one specific thing. A full snapshot would overdeliver.

## 4. Edge cases and failure modes

### Extract
- **Pagination missed:** page one is analyzed as if it were everything.
- **Error treated as data:** a login page, an error body with status 200, or a rate-limit message is parsed as records.
- **Credentials:** keys echoed in chat, saved in output files, or left in logged URLs.
- **Unsafe calls:** a pasted curl command may use POST or DELETE and change remote data.
- **Missing Excel reader:** .xlsx fails with an import error because openpyxl is not installed.
- **Wrong table:** Excel files with several sheets, title rows or merged cells; JSON with several nested arrays.
- **Paste damage:** lost delimiters, wrapped lines, truncated rows, embedded totals rows.
- **Encoding on Windows:** UTF-8 BOM, cp1252 and UTF-16 files; console errors when printing non-ASCII text.
- **Size:** a huge file exhausts memory, or raw rows flood the context window.

### Transform
- **Silent cleaning:** rows dropped or values filled in without telling the user.
- **Cleaning removes the finding:** outliers or duplicates are discarded before they are reported.
- **Type mistakes:** ZIP codes and IDs lose leading zeros; IDs get averaged; "1,234", "$5" and "12%" stay text.
- **pandas 3 differences:** text columns infer to a string dtype rather than `object`, and chained assignment does not modify the original, so code written from older habits can skip columns or lose edits.
- **Date ambiguity:** 03/04/2026 read in the wrong order; mixed time zones; epoch seconds versus milliseconds.
- **Disguised missing values:** -999, 0, "N/A" and 1970-01-01 treated as real values.
- **Mixed units or currencies** in a single column.

### Analyze
- **False trends:** a line through a handful of points, or a partial final period that looks like a collapse.
- **Seasonality** reported as growth or as anomalies.
- **Outlier flood:** skewed data makes simple z-score or IQR rules flag a large share of normal rows.
- **Masking:** extreme values inflate the standard deviation and hide themselves.
- **Constant or near-constant columns:** zero spread causes division errors or flags every change.
- **Many comparisons:** testing every column pair makes chance correlations likely.
- **Mixed groups:** an aggregate trend reverses within subgroups, or a value is unusual only within its own group.
- **No time column:** row order is treated as time and a trend is invented.
- **Tiny or empty data:** statistics reported on 0, 1 or 5 rows.

### Report
- **Invented causes:** "sales fell because of the holiday" with nothing in the data to support it.
- **Forced findings:** problems manufactured when the data is unremarkable.
- **Data error versus real event:** the user is not told which one an outlier probably is, or that it is unclear.
- **Buried lead:** pages of per-column statistics ahead of the one thing that matters.
- **Hidden limits:** sampling, truncation, failed parses or skipped columns left out.
- **Personal data** repeated in the summary or saved to disk unnoticed.
- **Instructions inside the data:** text in a cell or API response followed as if the user wrote it.

## 5. Inputs and outputs

### Inputs
- **Required, one of:** API URL or curl command; local file (CSV, TSV, JSON, JSONL; Excel, Parquet or SQLite possibly); pasted table, JSON or loosely structured text.
- **Optional:** auth details, preferably as an environment variable name; what the data represents; a focus question; date range; key columns; output location.

### Outputs
- **Snapshot (core):**
  - source, row and column counts, period covered
  - headline: what the data says
  - trends with size, period and strength of evidence
  - ranked outliers with row or key, value, expected range, why each matters, and likely error versus real event
  - data quality problems and every cleaning action, with counts
  - limits of the analysis
- **Possible artifacts:** cleaned dataset, machine-readable findings, saved report, charts, untouched raw copy.
- **Failure output:** which stage failed, what was received, and what the user can supply to fix it.

## 6. Open questions

None of these block the design.

| # | Question | Status | Default |
|---|---|---|---|
| 1 | Where should "load" put the data? | Sensible default | Cleaned CSV in a local output folder; the original is never modified |
| 2 | What form should the snapshot take? | Sensible default | Short summary in chat plus a saved Markdown report; no charts unless asked |
| 3 | Which APIs matter most, and how do they authenticate? | Sensible default | Any free HTTP GET endpoint returning JSON or CSV; no auth, or a key read from an environment variable |
| 4 | Is there a usual domain with its own idea of "worrisome"? | Sensible default | Domain-neutral; rank by size of deviation and share of data affected, adjusted by any context the user gives |
| 5 | Will the same source be rerun to see what changed? | Sensible default | One-off snapshots; no scheduling or comparison between runs |
| 6 | Is installing openpyxl acceptable for Excel files? | Sensible default | Never install silently; when an .xlsx arrives, offer the install or ask for a CSV export |
