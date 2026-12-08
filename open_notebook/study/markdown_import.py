"""Read a study programme written in Markdown into a plan, courses and topics.

The format is the one people already write programmes in (see
`tests/fixtures/study_programme.md`):

- `# Title` names the plan; the text up to the first numbered section is its
  description.
- A heading `### CODE — Course title` (CODE like `QF05` or `EXT01`) opens a
  course. Its checklist items (`- [ ] ...` / `- [x] ...`) are the topics, in
  order; `**1. Topic title:** details` splits into a title and a description.
- A line of `**Key:** value` pairs separated by `·` under the course heading
  carries difficulty (`2/5`), hours (`20–30 h`), prerequisites and status.
  Any other paragraph of the course section becomes its description.
- A table whose header names a code column and a course column (Código /
  Cadeira, Code / Course) adds difficulty, hours, priority and status per code.
- Courses under a heading that says optional (opcional, optional,
  especialização) are optional; the others are the core.

Only data comes out of here: nothing is executed or fetched, and every value
is bounded (see the limits below), so a hostile document can't grow a plan
without bound.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from open_notebook.exceptions import InvalidInputError

MAX_MARKDOWN_CHARS = 500_000
MAX_COURSES = 200
MAX_TOPICS_PER_COURSE = 300
MAX_TOPICS = 3_000

TITLE_MAX = 300
CODE_MAX = 32
TEXT_MAX = 20_000
SHORT_MAX = 120
PREREQ_MAX = 2_000

COURSE_STATUSES = ("planned", "next", "in_progress", "completed", "paused")
TOPIC_STATUSES = ("todo", "in_progress", "done", "review")

# Linear patterns only (no two quantifiers that can match the same spaces): the
# import runs on the API's event loop. Trailing `#`s and spaces are stripped in code.
_HEADING = re.compile(r"^(#{1,6})[ \t]+(.*)$")
# Lines longer than this are never matched against the patterns: plain text.
MAX_PATTERN_LINE = 2_000
_COURSE_HEADING = re.compile(
    r"^(?P<code>[A-Za-z]{1,8}[-_]?\d{1,4}[A-Za-z]?)\s*(?:[—–:-]|\s-\s)\s*(?P<title>.+)$"
)
_CHECK_ITEM = re.compile(
    r"^[ ]{0,3}[-*+][ \t]+\[(?P<mark>[ xX])\][ \t]+(?P<text>\S.*)$"
)
_BOLD_LEAD = re.compile(r"^\*\*(?P<bold>.+?)\*\*\s*(?P<rest>.*)$")
_TOPIC_NUMBER = re.compile(r"^\d{1,3}[.)]\s*")
_META_PAIR = re.compile(r"\*\*(?P<key>[^*]{1,60}?):?\*\*:?\s*(?P<value>[^·]*)")
_DIFFICULTY = re.compile(r"(?<![\d.,])([1-5])\s*/\s*5\b")
_HOURS = re.compile(
    r"(?<![\d.,])(\d{1,5}(?:[.,]\d+)?)\s*(?:[–—-]\s*(\d{1,5}(?:[.,]\d+)?))?\s*(?:h\b|horas?\b|hours?\b)?",
    re.IGNORECASE,
)
_TABLE_SEPARATOR = re.compile(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_OPTIONAL_WORDS = ("opcion", "optional", "especializa", "elective")
# A table state that only restates «not started» adds nothing to the status.
_NOT_STARTED_NOTES = ("por estudar", "por iniciar", "to do", "todo", "not started")


@dataclass
class ParsedTopic:
    title: str
    description: Optional[str] = None
    done: bool = False


@dataclass
class ParsedCourse:
    code: Optional[str]
    title: str
    track: str = "core"
    description: Optional[str] = None
    difficulty: Optional[int] = None
    hours_min: Optional[float] = None
    hours_max: Optional[float] = None
    priority: Optional[str] = None
    status: str = "planned"
    status_note: Optional[str] = None
    prerequisites: Optional[str] = None
    topics: List[ParsedTopic] = field(default_factory=list)


@dataclass
class ParsedPlan:
    title: str
    description: Optional[str]
    courses: List[ParsedCourse]


def _heading(line: str) -> Optional[Tuple[int, str]]:
    """(level, text) of a Markdown heading, or None."""
    if len(line) > MAX_PATTERN_LINE:
        return None
    m = _HEADING.match(line)
    if not m:
        return None
    text = m.group(2).strip().rstrip("#").strip()
    return len(m.group(1)), text


def _check_item(line: str):
    if len(line) > MAX_PATTERN_LINE:
        return None
    return _CHECK_ITEM.match(line.rstrip())


def _fold(text: str) -> str:
    """Lower case without accents, for matching keywords."""
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def _clip(text: Optional[str], limit: int) -> Optional[str]:
    if text is None:
        return None
    text = text.strip()
    if not text:
        return None
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _strip_markup(text: str) -> str:
    """Bold/italic markers and stray pipes out of a short label."""
    return re.sub(r"[*_`]+", "", text).strip()


def _number(raw: str) -> float:
    return float(raw.replace(",", "."))


def parse_hours(text: str) -> Tuple[Optional[float], Optional[float]]:
    """`20–30 h` → (20, 30); `0` → (0, 0); nothing numeric → (None, None)."""
    match = _HOURS.search(text)
    if not match:
        return None, None
    low = _number(match.group(1))
    high = _number(match.group(2)) if match.group(2) else low
    if low > high:
        low, high = high, low
    if high > 100_000:
        return None, None
    return low, high


def parse_difficulty(text: str) -> Optional[int]:
    match = _DIFFICULTY.search(text)
    return int(match.group(1)) if match else None


def course_status_from_text(text: str) -> Optional[str]:
    """Map a free-text state («Concluída», «Próxima cadeira»…) to a status."""
    folded = _fold(text)
    if any(w in folded for w in ("conclu", "complet", "done", "finished")):
        return "completed"
    if any(w in folded for w in ("proxim", "next")):
        return "next"
    if any(
        w in folded
        for w in ("parcial", "em curso", "a estudar", "in progress", "partial")
    ):
        return "in_progress"
    if any(w in folded for w in ("pausa", "paused", "on hold")):
        return "paused"
    return None


def _split_row(line: str) -> List[str]:
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|"):
        body = body[:-1]
    return [cell.strip() for cell in body.split("|")]


def _is_optional_heading(text: str) -> bool:
    folded = _fold(text)
    return any(word in folded for word in _OPTIONAL_WORDS)


@dataclass
class _TableRow:
    code: str
    cells: Dict[str, str]
    labels: Dict[str, str]
    optional: bool


def _column_role(header: str) -> Optional[str]:
    folded = _fold(_strip_markup(header))
    if folded in ("codigo", "code", "cod.", "id"):
        return "code"
    if folded.startswith(
        ("cadeira", "course", "disciplina", "modulo", "module", "unidade")
    ):
        return "title"
    if folded.startswith(("dificuldade", "difficulty")):
        return "difficulty"
    if folded.startswith(("horas", "hours", "esforco", "effort", "carga")):
        return "hours"
    if folded.startswith(("prioridade", "priority")):
        return "priority"
    if folded.startswith(("estado", "status", "state")):
        return "status"
    if folded.startswith(("quando", "when")):
        return "when"
    return None


def _read_tables(lines: List[str]) -> Dict[str, _TableRow]:
    """Course rows of every table with a code column and a course column."""
    rows: Dict[str, _TableRow] = {}
    optional_section = False
    i = 0
    while i < len(lines):
        line = lines[i]
        heading = _heading(line)
        if heading:
            level = heading[0]
            if level <= 3:
                optional_section = _is_optional_heading(heading[1])
            i += 1
            continue
        if (
            line.lstrip().startswith("|")
            and i + 1 < len(lines)
            and _TABLE_SEPARATOR.match(lines[i + 1].strip())
        ):
            headers = _split_row(line)
            roles = [_column_role(h) for h in headers]
            labels = {r: _strip_markup(h) for r, h in zip(roles, headers) if r}
            i += 2
            body: List[str] = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                body.append(lines[i])
                i += 1
            if "code" not in roles or "title" not in roles:
                continue
            for raw in body:
                cells = _split_row(raw)
                values: Dict[str, str] = {}
                for role, cell in zip(roles, cells):
                    if role:
                        values[role] = cell
                code = _strip_markup(values.get("code", ""))
                if not code or not re.fullmatch(
                    r"[A-Za-z]{1,8}[-_]?\d{1,4}[A-Za-z]?", code
                ):
                    continue
                rows.setdefault(
                    code.upper(),
                    _TableRow(code.upper(), values, labels, optional_section),
                )
            continue
        i += 1
    return rows


def _meta_pairs(line: str) -> List[Tuple[str, str]]:
    return [
        (_fold(m.group("key")).strip(), m.group("value").strip())
        for m in _META_PAIR.finditer(line)
    ]


def _is_meta_line(line: str) -> bool:
    pairs = _meta_pairs(line)
    if not pairs:
        return False
    keys = {key for key, _ in pairs}
    return any(
        key.startswith(
            (
                "dificuldade",
                "difficulty",
                "esforco",
                "effort",
                "pre-requisitos",
                "prerequisit",
                "pre-requisites",
                "horas",
                "hours",
            )
        )
        for key in keys
    )


def _apply_meta(course: ParsedCourse, line: str) -> None:
    for key, value in _meta_pairs(line):
        value = value.strip().rstrip(".").strip()
        if key.startswith(("dificuldade", "difficulty")):
            course.difficulty = parse_difficulty(value) or course.difficulty
        elif key.startswith(("esforco", "effort", "horas", "hours", "carga")):
            low, high = parse_hours(value)
            if low is not None:
                course.hours_min, course.hours_max = low, high
        elif key.startswith(
            ("pre-requisitos", "prerequisit", "pre-requisites", "requisitos")
        ):
            course.prerequisites = _clip(value, PREREQ_MAX)
        elif key.startswith(("estado", "status")):
            course.status_note = _clip(_strip_markup(value), SHORT_MAX)
            status = course_status_from_text(value)
            if status:
                course.status = status


def _topic_from_text(text: str, done: bool) -> ParsedTopic:
    text = text.strip()
    bold = _BOLD_LEAD.match(text)
    if bold:
        title = _TOPIC_NUMBER.sub("", bold.group("bold").strip()).rstrip(":").strip()
        rest = bold.group("rest").lstrip(":").strip()
        if title:
            return ParsedTopic(
                title=_clip(_strip_markup(title), TITLE_MAX) or title[:TITLE_MAX],
                description=_clip(rest, TEXT_MAX),
                done=done,
            )
    plain = _TOPIC_NUMBER.sub("", text)
    title = _clip(_strip_markup(plain), TITLE_MAX) or "—"
    return ParsedTopic(title=title, description=None, done=done)


def _derive_status(course: ParsedCourse, explicit: Optional[str]) -> None:
    done = sum(1 for t in course.topics if t.done)
    total = len(course.topics)
    if explicit:
        course.status = explicit
    elif total and done == total:
        course.status = "completed"
    elif done:
        course.status = "in_progress"


def parse_programme(markdown: str) -> ParsedPlan:
    """Parse a programme. Raises InvalidInputError when nothing usable is in it."""
    if not isinstance(markdown, str) or not markdown.strip():
        raise InvalidInputError("The programme is empty")
    if len(markdown) > MAX_MARKDOWN_CHARS:
        raise InvalidInputError(
            f"The programme is too long (more than {MAX_MARKDOWN_CHARS} characters)"
        )
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")

    title: Optional[str] = None
    description_lines: List[str] = []
    in_intro = True
    courses: List[ParsedCourse] = []
    current: Optional[ParsedCourse] = None
    current_level = 0
    current_desc: List[str] = []
    explicit_status: Dict[int, Optional[str]] = {}
    optional_section = False
    total_topics = 0
    in_fence = False

    def close_course() -> None:
        nonlocal current, current_desc
        if current is not None:
            current.description = _clip("\n".join(current_desc).strip(), TEXT_MAX)
        current = None
        current_desc = []

    for line in lines:
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
        heading = None if in_fence else _heading(line)
        if heading:
            level, text = heading
            if level == 1 and title is None:
                title = _clip(_strip_markup(text), TITLE_MAX)
                continue
            course_match = _COURSE_HEADING.match(_strip_markup(text))
            if course_match and level >= 2:
                close_course()
                if len(courses) >= MAX_COURSES:
                    raise InvalidInputError(f"More than {MAX_COURSES} courses")
                in_intro = False
                current = ParsedCourse(
                    code=_clip(course_match.group("code").upper(), CODE_MAX),
                    title=_clip(course_match.group("title"), TITLE_MAX) or "—",
                    track="optional" if optional_section else "core",
                )
                current_level = level
                explicit_status[len(courses)] = None
                courses.append(current)
                continue
            if current is not None and level <= current_level:
                close_course()
            if level <= 3 and current is None:
                optional_section = _is_optional_heading(text)
            if in_intro:
                if level == 2 and not description_lines and not re.match(r"^\d", text):
                    description_lines.append(text)
                    continue
                in_intro = False
            if current is not None:
                current_desc.append(line)
            continue

        if in_intro:
            if stripped == "---":
                in_intro = False
                continue
            if title is not None:
                description_lines.append(line)
            continue

        if current is None:
            continue

        check = None if in_fence else _check_item(line)
        if check:
            if len(current.topics) >= MAX_TOPICS_PER_COURSE:
                raise InvalidInputError(
                    f"More than {MAX_TOPICS_PER_COURSE} topics in {current.code or current.title}"
                )
            total_topics += 1
            if total_topics > MAX_TOPICS:
                raise InvalidInputError(f"More than {MAX_TOPICS} topics")
            current.topics.append(
                _topic_from_text(check.group("text"), check.group("mark") in "xX")
            )
            continue
        if not in_fence and len(line) <= MAX_PATTERN_LINE and _is_meta_line(line):
            _apply_meta(current, line)
            explicit_status[courses.index(current)] = (
                course_status_from_text(current.status_note or "")
                if current.status_note
                else None
            )
            continue
        if stripped == "---":
            close_course()
            continue
        current_desc.append(line)

    close_course()

    if not courses:
        raise InvalidInputError(
            "No course found: write each course as a heading like «### QF01 — Title»"
        )

    table = _read_tables(lines)
    for index, course in enumerate(courses):
        row = table.get((course.code or "").upper())
        explicit = explicit_status.get(index)
        if row is not None:
            cells = row.cells
            if row.optional:
                course.track = "optional"
            if course.difficulty is None and cells.get("difficulty"):
                course.difficulty = parse_difficulty(cells["difficulty"])
            if course.hours_min is None and cells.get("hours"):
                low, high = parse_hours(_strip_markup(cells["hours"]))
                course.hours_min, course.hours_max = low, high
            if cells.get("priority"):
                priority = _strip_markup(cells["priority"])
                if course_status_from_text(priority) != "completed":
                    course.priority = _clip(priority, SHORT_MAX)
            if cells.get("status"):
                note = _strip_markup(cells["status"])
                from_table = course_status_from_text(note)
                if from_table:
                    explicit = from_table
                if not course.status_note and _fold(note) not in _NOT_STARTED_NOTES:
                    course.status_note = _clip(note, SHORT_MAX)
            if cells.get("when"):
                when = _strip_markup(cells["when"])
                label = row.labels.get("when") or "When"
                course.description = _clip(
                    "\n\n".join(
                        p for p in (f"**{label}:** {when}", course.description) if p
                    ),
                    TEXT_MAX,
                )
        _derive_status(course, explicit)

    description = _clip("\n".join(description_lines).strip(), TEXT_MAX)
    return ParsedPlan(
        title=title or _clip(courses[0].title, TITLE_MAX) or "Plano de estudo",
        description=description,
        courses=courses,
    )
