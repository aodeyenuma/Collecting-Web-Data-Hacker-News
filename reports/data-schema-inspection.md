# Hacker News Top-300 CSV: Schema and Duplicate Inspection

## Scope and method

Inspected the complete `data/hn_top_300.csv` (all rows and columns) with
`pandas.read_csv`. Checked inferred dtypes, nulls and blank strings, exact row
duplicates, repeated values and candidate story keys, numeric ranges, rank
sequence, and non-missing URL syntax. Also checked the repository's `data/`
directory for a JSON record source that could provide Hacker News item IDs.
No network requests or file changes were made to the dataset.

## Dataset shape and schema

The CSV contains **300 rows** and its exact column order is:
`Rank`, `Title`, `URL`, `Points`.

| Column | Pandas-inferred dtype | Nulls | Recommended semantic dtype | Rationale |
|---|---|---:|---|---|
| `Rank` | `int64` | 0 | Nullable integer (`Int64`) | 1-based position in the fetched top-story list; integer-valued and unique in this file. Nullable integer remains robust if later extracts contain missing ranks. |
| `Title` | `str` | 0 | String (`string`) | Text label; should remain textual rather than being parsed or normalized implicitly. |
| `URL` | `str` | 5 | Nullable string (`string`) | Link text; five missing URLs are represented as CSV empty fields and inferred as null by pandas. |
| `Points` | `int64` | 0 | Nullable integer (`Int64`) | Integer story score; missing-value-capable integer type accommodates incomplete future extracts. |

Pandas inferred `Rank` and `Points` as `int64`, and `Title` and `URL` as
`str` (pandas string dtype under the installed version). The CSV has no
whitespace-only string values. Null counts are 0 for `Rank`, 0 for `Title`,
5 for `URL`, and 0 for `Points`.

## Duplicate inspection

- **Exact duplicate rows:** none (0 duplicate rows; 0 excess duplicates).
- **Hacker News item IDs:** no JSON/source record containing item IDs is present
  in the repository's `data/` directory, and the CSV has no ID column. Thus,
  story identity cannot be verified by API key from this dataset.
- **Repeated `Title` + non-null `URL` candidate records:** two groups (four
  rows total; two excess occurrences). Both groups have different ranks and
  point counts, so they are not exact duplicate records:

| Title | URL | Rank / Points |
|---|---|---|
| `"This message has been on the screen for almost two hours now."` | `https://unsung.aresluna.org/this-message-has-been-on-the-screen-for-almost-two-hours-now/` | 13 / 42; 235 / 5 |
| `Opus 5.5 and Fable 5.2 made my overoptimized Rust code more overoptimized` | `https://minimaxir.com/2026/11/opus-fable/` | 122 / 20; 179 / 12 |

These are repeated title-and-URL records, not conclusively confirmed duplicate
items: the API item IDs are unavailable in the CSV.

## Validation checks

- `Rank` spans 1–300, is unique, and exactly follows the sequence 1 through
  300.
- `Points` spans 1–2863; all 300 values are positive whole numbers.
- Of the 295 non-null URLs, 293 use `https` and 2 use `http`; all 295 have an
  HTTP(S) scheme and a non-empty host.
