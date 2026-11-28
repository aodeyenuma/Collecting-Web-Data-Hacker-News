# Collecting Web Data: Hacker News

This project collects Hacker News top stories through the official Firebase API
and checks the API's current front-page IDs against the live
https://news.ycombinator.com/ page.

## Setup

```powershell
python -m pip install -r requirements.txt
```

## Run

```powershell
python collect_hn.py --output hn_stories.json
```

The collector requests the first 300 top-story IDs and fetches their item
records with a maximum of four concurrent requests. Each API request has a
15-second timeout, retries transient/network failures up to four attempts with
exponential backoff, and pauses briefly between attempts/requests. Story rows
are prepared with pandas and include `Rank` (1-based API-list position),
`Title`, `URL`, and `Points` (the API `score`). Stories without a URL use JSON
`null`; missing/deleted items and IDs that still fail after retries are listed
separately.

The JSON file also includes a comparison of the first 30 API IDs with story
IDs parsed from the live front page. The output path defaults to
`hn_stories.json`.

To write the same top-300 API data as CSV without requesting the HTML front
page, run:

```powershell
python collect_hn.py --format csv --output data\hn_top_300.csv
```

The CSV columns are `Rank`, `Title`, `URL`, and `Points`. Missing URLs are
empty. Null/deleted or persistently failed item records keep their rank and
produce a row with blank story fields; the CLI reports their counts.

Before requesting the HTML page, the collector fetches and checks
`robots.txt`. It stops with an error if that file cannot be retrieved or the
front page is disallowed, and honors its crawl delay (currently 30 seconds).
The HTML check makes one request to the front page only; no disallowed paths
are requested.

## Tests

Run the offline tests with:

```powershell
python -m unittest discover -s tests
```

Tests use mocked HTTP responses and do not contact Hacker News or its API.
