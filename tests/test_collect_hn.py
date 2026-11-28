import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

import pandas as pd
import requests

from collect_hn import (
    API_ROOT,
    FRONT_PAGE_URL,
    MAX_CONCURRENT_REQUESTS,
    POLITE_PAUSE_SECONDS,
    ROBOTS_URL,
    RobotsPolicyError,
    collect,
    collect_csv,
)


class FakeResponse:
    def __init__(self, *, text="", data=None, status_code=200):
        self.text = text
        self.data = data
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(
                f"HTTP {self.status_code}",
                response=self,
            )

    def json(self):
        return self.data


class FakeSession:
    def __init__(self, responses):
        self.responses = responses
        self.requested_urls = []
        self.lock = threading.Lock()

    def get(self, url, timeout):
        with self.lock:
            self.requested_urls.append(url)
        response = self.responses[url]
        if isinstance(response, list):
            response = response.pop(0)
        if callable(response):
            response = response(url, timeout)
        return response


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.robots = FakeResponse(
            text="User-agent: *\nCrawl-delay: 30\nDisallow: /login\n"
        )

    def test_collects_and_compares_records_with_rank_and_missing_url(self):
        session = FakeSession(
            {
                ROBOTS_URL: self.robots,
                f"{API_ROOT}/topstories.json": FakeResponse(data=[101, 202]),
                f"{API_ROOT}/item/101.json": FakeResponse(
                    data={"id": 101, "title": "First", "url": "https://example.com", "score": 5}
                ),
                f"{API_ROOT}/item/202.json": FakeResponse(
                    data={"id": 202, "title": "Ask HN: Second", "score": 3}
                ),
                FRONT_PAGE_URL: FakeResponse(
                    text=(
                        '<table><tr class="athing" id="101"><td>First</td></tr>'
                        '<tr class="athing" id="303"><td>Other</td></tr></table>'
                    )
                ),
            }
        )
        sleeps = []

        with tempfile.TemporaryDirectory() as directory:
            output_path = Path(directory) / "stories.json"
            result = collect(session, output_path, clock=lambda: 0, sleeper=sleeps.append)
            saved = json.loads(output_path.read_text(encoding="utf-8"))

        self.assertIn(30, sleeps)
        self.assertEqual(sleeps.count(POLITE_PAUSE_SECONDS), 3)
        self.assertEqual(result, saved)
        self.assertEqual(
            result["stories"],
            [
                {"Rank": 1, "Title": "First", "URL": "https://example.com", "Points": 5},
                {"Rank": 2, "Title": "Ask HN: Second", "URL": None, "Points": 3},
            ],
        )
        self.assertEqual(result["comparison"]["matching_ids"], ["101"])
        self.assertEqual(result["comparison"]["api_only_ids"], ["202"])
        self.assertEqual(result["comparison"]["html_only_ids"], ["303"])
        self.assertFalse(result["comparison"]["same_order"])
        self.assertEqual(session.requested_urls.count(FRONT_PAGE_URL), 1)

    def test_does_not_fetch_front_page_when_robots_disallows_it(self):
        session = FakeSession(
            {
                ROBOTS_URL: FakeResponse(text="User-agent: *\nDisallow: /\n")
            }
        )

        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(RobotsPolicyError):
                collect(session, Path(directory) / "stories.json")

        self.assertEqual(session.requested_urls, [ROBOTS_URL])

    def test_reports_null_and_deleted_items_as_unavailable(self):
        session = FakeSession(
            {
                ROBOTS_URL: self.robots,
                f"{API_ROOT}/topstories.json": FakeResponse(data=[101, 102]),
                f"{API_ROOT}/item/101.json": FakeResponse(data=None),
                f"{API_ROOT}/item/102.json": FakeResponse(data={"id": 102, "deleted": True}),
                FRONT_PAGE_URL: FakeResponse(text='<tr class="athing" id="101"></tr>'),
            }
        )

        with tempfile.TemporaryDirectory() as directory:
            result = collect(
                session,
                Path(directory) / "stories.json",
                clock=iter([0, 31]).__next__,
                sleeper=lambda _: None,
            )

        self.assertEqual(result["stories"], [])
        self.assertEqual(result["unavailable_story_ids"], [101, 102])
        self.assertEqual(result["failed_story_ids"], [])

    def test_retries_transient_errors_with_exponential_backoff(self):
        session = FakeSession(
            {
                ROBOTS_URL: self.robots,
                f"{API_ROOT}/topstories.json": FakeResponse(data=[42]),
                f"{API_ROOT}/item/42.json": [
                    FakeResponse(status_code=503),
                    FakeResponse(data={"id": 42, "title": "Recovered", "score": 8}),
                ],
                FRONT_PAGE_URL: FakeResponse(text='<tr class="athing" id="42"></tr>'),
            }
        )
        sleeps = []

        with tempfile.TemporaryDirectory() as directory:
            result = collect(
                session,
                Path(directory) / "stories.json",
                clock=iter([0, 31]).__next__,
                sleeper=sleeps.append,
            )

        self.assertIn(0.5, sleeps)
        self.assertEqual(
            [url for url in session.requested_urls if url.endswith("/item/42.json")],
            [f"{API_ROOT}/item/42.json"] * 2,
        )
        self.assertEqual(result["stories"][0]["Title"], "Recovered")

    def test_csv_mode_writes_requested_columns_without_html_or_robots(self):
        session = FakeSession(
            {
                f"{API_ROOT}/topstories.json": FakeResponse(data=[101, 202]),
                f"{API_ROOT}/item/101.json": FakeResponse(
                    data={"id": 101, "title": "First", "url": "https://example.com", "score": 5}
                ),
                f"{API_ROOT}/item/202.json": FakeResponse(data={"id": 202, "title": "Ask HN", "score": 3}),
            }
        )

        with tempfile.TemporaryDirectory() as directory:
            output_path = Path(directory) / "data" / "top_stories.csv"
            result = collect_csv(session, output_path, sleeper=lambda _: None)
            table = pd.read_csv(output_path)

        self.assertEqual(list(table.columns), ["Rank", "Title", "URL", "Points"])
        self.assertEqual(len(table), 2)
        self.assertEqual(result["record_count"], 2)
        self.assertEqual(table.loc[0].to_dict(), {
            "Rank": 1,
            "Title": "First",
            "URL": "https://example.com",
            "Points": 5,
        })
        self.assertTrue(pd.isna(table.loc[1, "URL"]))
        self.assertEqual(
            session.requested_urls,
            [
                f"{API_ROOT}/topstories.json",
                f"{API_ROOT}/item/101.json",
                f"{API_ROOT}/item/202.json",
            ],
        )

    def test_collects_only_first_300_with_four_concurrent_requests(self):
        active = 0
        max_active = 0
        active_lock = threading.Lock()
        story_ids = list(range(1, 306))
        requested_urls = []

        def responder(url, timeout):
            nonlocal active, max_active
            requested_urls.append(url)
            if url == ROBOTS_URL:
                return self.robots
            if url == f"{API_ROOT}/topstories.json":
                return FakeResponse(data=story_ids)
            if url == FRONT_PAGE_URL:
                return FakeResponse(text="")

            story_id = int(url.rsplit("/", 1)[-1].split(".", 1)[0])
            with active_lock:
                active += 1
                max_active = max(max_active, active)
            time.sleep(0.01)
            with active_lock:
                active -= 1
            return FakeResponse(data={"id": story_id, "title": f"Story {story_id}", "score": story_id})

        session = FakeSession({})
        session.get = responder

        with tempfile.TemporaryDirectory() as directory:
            result = collect(
                session,
                Path(directory) / "stories.json",
                clock=iter([0, 31]).__next__,
                sleeper=lambda _: None,
            )

        session.requested_urls = requested_urls
        self.assertEqual(len(result["stories"]), 300)
        self.assertEqual(result["stories"][0]["Rank"], 1)
        self.assertEqual(result["stories"][-1]["Rank"], 300)
        self.assertLessEqual(max_active, MAX_CONCURRENT_REQUESTS)
        self.assertEqual(max_active, MAX_CONCURRENT_REQUESTS)
        self.assertNotIn(f"{API_ROOT}/item/301.json", session.requested_urls)


if __name__ == "__main__":
    unittest.main()
