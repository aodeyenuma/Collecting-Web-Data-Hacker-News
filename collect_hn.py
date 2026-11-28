import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.robotparser import RobotFileParser

import pandas as pd
import requests
from bs4 import BeautifulSoup


API_ROOT = "https://hacker-news.firebaseio.com/v0"
ROBOTS_URL = "https://news.ycombinator.com/robots.txt"
FRONT_PAGE_URL = "https://news.ycombinator.com/"
USER_AGENT = "hn-statistics-project/1.0"
REQUEST_TIMEOUT = 15
TOP_STORY_COUNT = 300
MAX_CONCURRENT_REQUESTS = 4
MAX_REQUEST_ATTEMPTS = 4
BACKOFF_BASE_SECONDS = 0.5
MAX_BACKOFF_SECONDS = 4
POLITE_PAUSE_SECONDS = 0.1
FRONT_PAGE_STORY_COUNT = 30
STORY_COLUMNS = ["Rank", "Title", "URL", "Points"]


class RobotsPolicyError(RuntimeError):
    pass


def fetch_json_with_retry(session, url, sleeper=time.sleep):
    for attempt in range(MAX_REQUEST_ATTEMPTS):
        try:
            response = session.get(url, timeout=REQUEST_TIMEOUT)
            response.raise_for_status()
            return response.json()
        except requests.RequestException as exc:
            response = getattr(exc, "response", None)
            status_code = getattr(response, "status_code", None)
            retryable = status_code is None or status_code == 429 or status_code >= 500
            if not retryable or attempt == MAX_REQUEST_ATTEMPTS - 1:
                raise
            sleeper(min(BACKOFF_BASE_SECONDS * (2**attempt), MAX_BACKOFF_SECONDS))
        finally:
            sleeper(POLITE_PAUSE_SECONDS)


def fetch_story(session, rank, story_id, sleeper):
    try:
        story = fetch_json_with_retry(
            session,
            f"{API_ROOT}/item/{story_id}.json",
            sleeper=sleeper,
        )
        if story is None or (isinstance(story, dict) and story.get("deleted")):
            return rank, story_id, None, None
        if not isinstance(story, dict):
            raise ValueError(f"Item response for story {story_id} was not an object")

        return rank, story_id, {
            "Rank": rank,
            "Title": story.get("title"),
            "URL": story.get("url"),
            "Points": story.get("score"),
        }, None
    except (requests.RequestException, ValueError) as exc:
        return rank, story_id, None, str(exc)


def fetch_top_story_records(session, sleeper=time.sleep):
    story_ids = fetch_json_with_retry(
        session,
        f"{API_ROOT}/topstories.json",
        sleeper=sleeper,
    )
    if not isinstance(story_ids, list) or any(type(story_id) is not int for story_id in story_ids):
        raise ValueError("The topstories API response was not a list of integer IDs")
    story_ids = story_ids[:TOP_STORY_COUNT]

    stories = []
    csv_rows = []
    unavailable_story_ids = []
    failed_story_ids = []
    with ThreadPoolExecutor(max_workers=MAX_CONCURRENT_REQUESTS) as executor:
        results = executor.map(
            lambda item: fetch_story(session, item[0], item[1], sleeper),
            enumerate(story_ids, start=1),
        )
        for rank, story_id, story, error in results:
            if error is not None:
                failed_story_ids.append({"rank": rank, "id": story_id, "error": error})
                csv_rows.append({"Rank": rank, "Title": None, "URL": None, "Points": None})
            elif story is None:
                unavailable_story_ids.append(story_id)
                csv_rows.append({"Rank": rank, "Title": None, "URL": None, "Points": None})
            else:
                stories.append(story)
                csv_rows.append(story)

    story_table = pd.DataFrame(stories, columns=STORY_COLUMNS, dtype=object)
    stories = story_table.where(pd.notna(story_table), None).to_dict(orient="records")
    return story_ids, stories, csv_rows, unavailable_story_ids, failed_story_ids


def collect_csv(session, output_path, sleeper=time.sleep):
    _, _, csv_rows, unavailable_story_ids, failed_story_ids = fetch_top_story_records(
        session,
        sleeper=sleeper,
    )
    table = pd.DataFrame(csv_rows, columns=STORY_COLUMNS)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(output_path, index=False, na_rep="")
    return {
        "record_count": len(csv_rows),
        "unavailable_story_ids": unavailable_story_ids,
        "failed_story_ids": failed_story_ids,
    }


def get_robots_policy(session):
    response = session.get(ROBOTS_URL, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    lines = response.text.splitlines()
    if not any(line.lstrip().lower().startswith("user-agent:") for line in lines):
        raise RobotsPolicyError("robots.txt could not be parsed: no User-agent directive found")

    parser = RobotFileParser()
    parser.set_url(ROBOTS_URL)
    parser.parse(lines)
    if not parser.can_fetch(USER_AGENT, FRONT_PAGE_URL):
        raise RobotsPolicyError("robots.txt disallows fetching the Hacker News front page")

    return parser.crawl_delay(USER_AGENT) or 0


def get_story_ids_from_html(html):
    soup = BeautifulSoup(html, "html.parser")
    return [
        row["id"]
        for row in soup.select("tr.athing[id]")
        if row["id"].isdigit()
    ]


def collect(
    session,
    output_path,
    clock=time.monotonic,
    sleeper=time.sleep,
    max_workers=MAX_CONCURRENT_REQUESTS,
):
    if max_workers != MAX_CONCURRENT_REQUESTS:
        raise ValueError(f"max_workers must be exactly {MAX_CONCURRENT_REQUESTS}")

    crawl_delay = get_robots_policy(session)
    robots_checked_at = clock()

    story_ids, stories, _, unavailable_story_ids, failed_story_ids = fetch_top_story_records(
        session,
        sleeper=sleeper,
    )

    remaining_delay = crawl_delay - (clock() - robots_checked_at)
    if remaining_delay > 0:
        sleeper(remaining_delay)

    response = session.get(FRONT_PAGE_URL, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    html_story_ids = get_story_ids_from_html(response.text)[:FRONT_PAGE_STORY_COUNT]
    api_front_page_ids = [str(story_id) for story_id in story_ids[:FRONT_PAGE_STORY_COUNT]]
    html_id_set = set(html_story_ids)
    api_id_set = set(api_front_page_ids)

    result = {
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "stories": stories,
        "unavailable_story_ids": unavailable_story_ids,
        "failed_story_ids": failed_story_ids,
        "comparison": {
            "api_front_page_ids": api_front_page_ids,
            "html_front_page_ids": html_story_ids,
            "matching_ids": [story_id for story_id in api_front_page_ids if story_id in html_id_set],
            "api_only_ids": [story_id for story_id in api_front_page_ids if story_id not in html_id_set],
            "html_only_ids": [story_id for story_id in html_story_ids if story_id not in api_id_set],
            "same_order": api_front_page_ids == html_story_ids,
        },
    }

    output_path = Path(output_path)
    output_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description="Collect Hacker News top stories and compare the live front page.")
    parser.add_argument(
        "--format",
        choices=("json", "csv"),
        default="json",
        help="Output format; CSV mode uses the API only and skips the front-page check.",
    )
    parser.add_argument("--output", help="Output path (default: hn_stories.json or hn_stories.csv)")
    args = parser.parse_args(argv)
    output_path = args.output or f"hn_stories.{args.format}"

    try:
        with requests.Session() as session:
            session.headers.update({"User-Agent": USER_AGENT})
            if args.format == "csv":
                result = collect_csv(session, output_path)
                if result["unavailable_story_ids"] or result["failed_story_ids"]:
                    print(
                        f"CSV has {result['record_count']} rows; "
                        f"{len(result['unavailable_story_ids'])} unavailable and "
                        f"{len(result['failed_story_ids'])} failed items are blank.",
                        file=sys.stderr,
                    )
            else:
                collect(session, output_path)
    except (requests.RequestException, RobotsPolicyError, ValueError, OSError) as exc:
        print(f"Collection failed: {exc}", file=sys.stderr)
        return 1

    print(f"Saved Hacker News stories to {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
