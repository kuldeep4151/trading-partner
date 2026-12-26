"""Lessons: fixed text, and every link from the screens points at a lesson that exists."""

import re
from importlib import resources

from tradeguide.web.lessons import BY_SLUG, FOR_CHECK, FOR_INSTRUCTION, LESSONS, as_json, link


def test_every_lesson_is_complete_and_unique():
    assert len(BY_SLUG) == len(LESSONS) == 12
    for lesson in LESSONS:
        assert lesson.title and lesson.summary and lesson.body and lesson.in_app
        assert all(url.startswith("https://www.sebi.gov.in/") for _, url in lesson.sources)


def test_every_link_from_the_screens_exists():
    assert set(FOR_INSTRUCTION.values()) | set(FOR_CHECK.values()) <= set(BY_SLUG)
    static = resources.files("tradeguide.web").joinpath("static")
    for page in static.iterdir():
        for slug in re.findall(r"/learn#([a-z-]+)", page.read_text()):
            assert slug in BY_SLUG, (page.name, slug)


def test_the_check_names_match_the_guard():
    from tradeguide.guard import check_idea  # noqa: F401  (the names below are the guard's)
    import inspect

    import tradeguide.guard as guard
    names = set(re.findall(r'add\("([^"]+)"', inspect.getsource(guard)))
    names |= {"Loss at the stop", "Daily and total limits", "Charges"}
    assert set(FOR_CHECK) == names


def test_links_and_json():
    assert link("costs") == {"slug": "costs", "title": BY_SLUG["costs"].title, "href": "/learn#costs"}
    assert link(None) is None
    assert as_json()[0]["slug"] == "nothing-to-do"
