# Study plans (Babel fork)

A study plan organises what a person studies: **plan → courses → topics**, plus the **study sessions** they log. The UI is the **Study** page (`frontend/src/app/(dashboard)/study/`); the API is `api/routers/study.py` over `open_notebook/study/`.

## Data

| Table | Holds | Links |
|---|---|---|
| `study_plan` | title, description, the programme's full Markdown (`program_markdown`, reference only), weekly target hours, archived | — |
| `study_course` | code, title, description, notes, difficulty 1–5, estimated hours (min/max), priority, status (`planned`, `next`, `in_progress`, `completed`, `paused`), status note, track (`core`/`optional`), prerequisites, position, `active_at` | `plan` (READONLY), `notebook` (optional) |
| `study_topic` | title, description, notes, status (`todo`, `in_progress`, `done`, `review`), `completed_at`, position | `plan`, `course` (both READONLY) |
| `study_session` | day (`YYYY-MM-DD`), minutes (1–1440), note | `plan`, `course`, `topic` (all READONLY; course and topic optional) |

The tables are defined by `open_notebook/study/schema.py` at every API start, after upstream's numbered migrations and outside them (like Babel's multi-user schema), so `_sbl_migrations` stays upstream's. They start with `PERMISSIONS NONE`; in multi-user mode `open_notebook/babel/schema.py` classifies them as each person's own data, with parent checks on create (a course only in an own plan, a topic only under an own course of that same plan, a session only on an own plan/course/topic that belong together) and, for a course's notebook link, on update too. Every text field has a length ASSERT matching the API's limits.

Behaviour:

- Changing a topic's status (or logging time on a course) records `active_at` on the course; starting a topic of a course still `planned`/`next` puts the course `in_progress`. «Up next» is the course marked `next`, else the course in progress with the latest `active_at`.
- Estimated study left = each unfinished course's hours × the share of its topics not yet learned; completed courses count 0.
- Deleting a plan deletes its courses, topics and sessions; deleting a course or topic deletes what hangs from it. A linked notebook is never deleted with them.

## Importing a programme (`POST /api/study/plans/import`)

`open_notebook/study/markdown_import.py` reads Markdown into a plan:

- `# Title` names the plan; the text up to the first numbered section (a leading `##` subtitle included) is its description.
- A heading `### CODE — Course title` (`CODE` like `QF05`, `EXT01`) opens a course; its checklist items (`- [ ]`, `- [x]`) are its topics in order. `**1. Topic title:** details` splits into title and description. Items inside code fences are ignored.
- A line of `**Key:** value` pairs separated by `·` gives difficulty (`4/5`), hours (`45–65 h`), prerequisites and status (`Estado`/`Status`).
- A table with a code column (Código/Code) and a course column (Cadeira/Course) adds difficulty, hours, priority, status and «when to study» per code.
- Courses under a heading that says optional (opcional, optional, especialização) are optional.
- Status words map to statuses: concluída/completed → `completed`, próxima/next → `next`, parcialmente/em curso/in progress → `in_progress`; with no status written, all topics ticked → `completed`, some → `in_progress`.

Limits: 500 000 characters, 200 courses, 300 topics per course, 3 000 topics. Nothing in the document is fetched or executed. The imported text is kept in `program_markdown`; editing it later doesn't change the courses.

## Tests

- `tests/test_study_markdown_import.py`: the parser, on `tests/fixtures/study_programme.md` (a made-up programme in the same format).
- `tests/babel_multiuser/test_babel_study_isolation.py`: the API and the permission rules on a real SurrealDB 2.7 (see [babel-multi-user.md](babel-multi-user.md#tests)).
