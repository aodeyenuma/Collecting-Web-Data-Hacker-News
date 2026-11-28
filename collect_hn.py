import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup


API_ROOT = "https://hacker-news.firebaseio.com/v0"
ROBOTS_URL = "https://news.ycombinator.com/robots.txt"
FRONT_PAGE_URL = "https://news.ycombinator.com/"
USER_AGENT = "hn-statistics-project/1.0"
REQUEST_TIMEOUT = 15
MAX_TOP_STORIES = 500
FRONT_PAGE_STORY_COUNT = 30


class RobotsPolicyError(RuntimeError):
    pass


def fetch_json(session, url):
    response = session.get(url, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    return response.json()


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


def collect(session, output_path, clock=time.monotonic, sleeper=time.sleep):
    crawl_delay = get_robots_policy(session)
    robots_checked_at = clock()

    story_ids = fetch_json(session, f"{API_ROOT}/topstories.json")
    if not isinstance(story_ids, list) or any(type(story_id) is not int for story_id in story_ids):
        raise ValueError("The topstories API response was not a list of integer IDs")
    story_ids = story_ids[:MAX_TOP_STORIES]

    stories = []
    unavailable_story_ids = []
    for story_id in story_ids:
        story = fetch_json(session, f"{API_ROOT}/item/{story_id}.json")
        if story is None:
            unavailable_story_ids.append(story_id)
        elif isinstance(story, dict):
            stories.append(story)
        else:
            raise ValueError(f"The item API response for story {story_id} was not an object")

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
    parser.add_argument("--output", default="hn_stories.json", help="JSON output path (default: hn_stories.json)")
    args = parser.parse_args(argv)

    try:
        with requests.Session() as session:
            session.headers.update({"User-Agent": USER_AGENT})
            collect(session, args.output)
    except (requests.RequestException, RobotsPolicyError, ValueError, OSError) as exc:
        print(f"Collection failed: {exc}", file=sys.stderr)
        return 1

    print(f"Saved Hacker News stories and front-page comparison to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
