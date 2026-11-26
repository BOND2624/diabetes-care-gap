"""The demo switch changes what Swagger lists and nothing else."""

from app.api.router import shown_in_docs
from app.api.routers import auth, campaigns, dashboard, outreach, patients, worklist


def test_shown_in_docs_normal_mode_lists_every_area() -> None:
    assert shown_in_docs(dashboard, demo_docs_only=False)
    assert shown_in_docs(worklist, demo_docs_only=False)


def test_shown_in_docs_demo_mode_lists_the_demo_areas() -> None:
    for area in (auth, patients, campaigns, outreach):
        assert shown_in_docs(area, demo_docs_only=True)


def test_shown_in_docs_demo_mode_hides_other_areas() -> None:
    assert not shown_in_docs(dashboard, demo_docs_only=True)
    assert not shown_in_docs(worklist, demo_docs_only=True)
