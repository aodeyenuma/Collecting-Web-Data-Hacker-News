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

The collector requests up to 500 IDs from the API and fetches each item's
details sequentially. The JSON file contains the returned story records,
unavailable item IDs, and a comparison of the first 30 API IDs with story IDs
parsed from the live front page. The output path defaults to `hn_stories.json`.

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
