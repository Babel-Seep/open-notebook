"""Reading a study programme in Markdown (open_notebook/study/markdown_import.py)."""

from pathlib import Path

import pytest

from open_notebook.exceptions import InvalidInputError
from open_notebook.study.markdown_import import (
    MAX_MARKDOWN_CHARS,
    MAX_TOPICS_PER_COURSE,
    parse_hours,
    parse_programme,
)

FIXTURE = Path(__file__).parent / "fixtures" / "study_programme.md"


@pytest.fixture(scope="module")
def plan():
    return parse_programme(FIXTURE.read_text(encoding="utf-8"))


def test_plan_title_and_description(plan):
    assert plan.title == "Applied Statistics Programme"
    assert plan.description.startswith("Self-study plan — version 1.0")
    assert "**Goal:**" in plan.description
    assert "Principles" not in plan.description


def test_every_course_in_order_with_its_track(plan):
    codes = [c.code for c in plan.courses]
    assert codes == ["ST01", "ST02", "ST03", "ST04", "ST05", "EXT01"]
    assert {c.code for c in plan.courses if c.track == "optional"} == {"EXT01"}


def test_topics_split_title_and_description(plan):
    st01 = plan.courses[0]
    assert len(st01.topics) == 3
    first = st01.topics[0]
    assert first.title == "Data types"
    assert first.description == "categorical, ordinal and numeric variables."
    assert not first.done
    # plain items: the whole text is the title
    ext01 = plan.courses[-1]
    assert ext01.topics[0].title == "Priors, likelihood and posterior."
    assert ext01.topics[0].description is None
    # the checklist line inside a code block is not a topic
    assert len(plan.courses[1].topics) == 4
    assert sum(len(c.topics) for c in plan.courses) == 20


def test_course_metadata_from_heading_line_and_table(plan):
    by_code = {c.code: c for c in plan.courses}
    st02 = by_code["ST02"]
    assert (st02.difficulty, st02.hours_min, st02.hours_max) == (3, 20, 30)
    assert st02.priority == "Essencial"
    assert st02.status == "in_progress"
    assert st02.status_note == "Parcialmente estudada"
    assert st02.prerequisites == "ST01"
    assert by_code["ST01"].status == "planned"
    assert by_code["ST01"].status_note == "Rever lacunas"
    assert by_code["ST04"].status == "next"
    assert by_code["ST04"].priority == "Muito alta"
    assert by_code["ST05"].status == "planned"
    assert by_code["ST05"].status_note is None  # «Por estudar» restates the status
    ext01 = by_code["EXT01"]
    assert (ext01.hours_min, ext01.hours_max) == (20, 30)
    assert ext01.description.startswith("**Quando estudar:** Se houver interesse")
    assert "**When it makes sense:**" in ext01.description


def test_completed_course(plan):
    st03 = {c.code: c for c in plan.courses}["ST03"]
    assert st03.status == "completed"
    assert (st03.hours_min, st03.hours_max) == (0, 0)
    assert all(t.done for t in st03.topics) and len(st03.topics) == 4
    # «Concluída» in the priority column is a state, not a priority
    assert st03.priority is None


def test_course_description_keeps_its_other_paragraphs(plan):
    st01 = plan.courses[0]
    assert st01.description.startswith("**Knowledge to gain:**")
    assert "**Selective review:**" in st01.description
    assert "Dificuldade" not in st01.description


def test_hours():
    assert parse_hours("20–30 h") == (20, 30)
    assert parse_hours("0 h") == (0, 0)
    assert parse_hours("12,5 horas") == (12.5, 12.5)
    assert parse_hours("nenhuma") == (None, None)


def test_status_from_checkboxes_when_no_state_is_written():
    md = """# Plan

### A1 — Started
- [x] one
- [ ] two

### A2 — Done
- [x] one
"""
    plan = parse_programme(md)
    assert [c.status for c in plan.courses] == ["in_progress", "completed"]


def test_checklists_in_code_fences_are_not_topics():
    md = """# Plan

### A1 — Course
```
- [ ] not a topic
```
- [ ] a topic
"""
    plan = parse_programme(md)
    assert [t.title for t in plan.courses[0].topics] == ["a topic"]


def test_refuses_documents_without_courses_or_too_big():
    with pytest.raises(InvalidInputError):
        parse_programme("# Only a title\n\nSome text.")
    with pytest.raises(InvalidInputError):
        parse_programme("")
    with pytest.raises(InvalidInputError):
        parse_programme("# T\n### A1 — x\n" + "a" * MAX_MARKDOWN_CHARS)
    many = "# T\n### A1 — x\n" + "- [ ] t\n" * (MAX_TOPICS_PER_COURSE + 1)
    with pytest.raises(InvalidInputError):
        parse_programme(many)


def test_long_values_are_clipped():
    md = "# T\n### A1 — " + "x" * 1000 + "\n- [ ] **" + "y" * 1000 + ":** z\n"
    course = parse_programme(md).courses[0]
    assert len(course.title) <= 300
    assert len(course.topics[0].title) <= 300


def test_hostile_lines_parse_in_linear_time():
    import time

    md = "# T\n### A1 — x\n# a" + " " * 20_000 + "x\n- [ ] " + " " * 32_000 + "\n"
    started = time.monotonic()
    parse_programme(md)
    assert time.monotonic() - started < 1.0
