import json
import tempfile
import unittest
from pathlib import Path

from collect_hn import (
    API_ROOT,
    FRONT_PAGE_URL,
    ROBOTS_URL,
    RobotsPolicyError,
    collect,
)


class FakeResponse:
    def __init__(self, *, text="", data=None):
        self.text = text
        self.data = data

    def raise_for_status(self):
        return None

    def json(self):
        return self.data


class FakeSession:
    def __init__(self, responses):
        self.responses = responses
        self.requested_urls = []

    def get(self, url, timeout):
        self.requested_urls.append(url)
        return self.responses[url]


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.robots = FakeResponse(
            text="User-agent: *\nCrawl-delay: 30\nDisallow: /login\n"
        )

    def test_collects_api_stories_waits_and_compares_front_page(self):
        session = FakeSession(
            {
                ROBOTS_URL: self.robots,
                f"{API_ROOT}/topstories.json": FakeResponse(data=[101, 202]),
                f"{API_ROOT}/item/101.json": FakeResponse(data={"id": 101, "title": "First"}),
                f"{API_ROOT}/item/202.json": FakeResponse(data={"id": 202, "title": "Second"}),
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

        self.assertEqual(sleeps, [30])
        self.assertEqual(result, saved)
        self.assertEqual(result["comparison"]["matching_ids"], ["101"])
        self.assertEqual(result["comparison"]["api_only_ids"], ["202"])
        self.assertEqual(result["comparison"]["html_only_ids"], ["303"])
        self.assertFalse(result["comparison"]["same_order"])
        self.assertEqual(session.requested_urls.count(FRONT_PAGE_URL), 1)

    def test_does_not_fetch_front_page_when_robots_disallows_it(self):
        session = FakeSession(
            {
                ROBOTS_URL: FakeResponse(
                    text="User-agent: *\nDisallow: /\n"
                )
            }
        )

        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(RobotsPolicyError):
                collect(session, Path(directory) / "stories.json")

        self.assertEqual(session.requested_urls, [ROBOTS_URL])

    def test_reports_unavailable_api_items(self):
        session = FakeSession(
            {
                ROBOTS_URL: self.robots,
                f"{API_ROOT}/topstories.json": FakeResponse(data=[101]),
                f"{API_ROOT}/item/101.json": FakeResponse(data=None),
                FRONT_PAGE_URL: FakeResponse(text='<tr class="athing" id="101"></tr>'),
            }
        )

        with tempfile.TemporaryDirectory() as directory:
            result = collect(
                session,
                Path(directory) / "stories.json",
                clock=iter([0, 31]).__next__,
                sleeper=lambda _: self.fail("delay should have elapsed"),
            )

        self.assertEqual(result["stories"], [])
        self.assertEqual(result["unavailable_story_ids"], [101])


if __name__ == "__main__":
    unittest.main()
