# Registry UI + read API — finishing plan

**Goal:** ship the web UI that exists on disk today as a reviewed, tested, packaged part of
`docket-server`: four read endpoints, one static single-page app, README section, green CI, and a wheel
where `/ui` actually works after install.

**Architecture:** the UI is a static page served by the same FastAPI app at `/ui`; it holds no data and
talks to the API with the operator's own bearer token (`sessionStorage`), so no new auth path exists.
The read endpoints (`service/inspect.py` → `api/routes_inspect.py`) exist because the UI needs one call
that answers "what is this agent right now"; they reuse `store` and enforce the same `require_role` /
`require_tenant` boundary as the rest of the API.

**Tech stack:** FastAPI + Starlette `StaticFiles`, plain ES2020 browser JS (no build step, no
dependencies), Postgres via existing store layer, pytest/ruff/mypy as configured.

**State when this plan starts:** work is done but **uncommitted** (`git status` shows modified
`app.py`, `routes_core.py`, `service/__init__.py`, `store/{__init__,deployments,promotions,versions}.py`,
new `web/`, `routes_inspect.py`, `service/inspect.py`, `tests/test_inspect.py`, `tests/test_ui.py`,
screenshots in `docs/screenshots/`). Everything below is verification, polish, packaging and delivery —
not greenfield.

---

## Task 0: Confirm the working tree is what we think it is

**Objective:** know exactly what is being shipped before touching anything else.

```bash
cd ~/projects/agentic-framework
git status --porcelain
git diff --stat
ls src/agent_registry/web        # index.html app.js style.css __init__.py
```

Expected: 3 new web assets + `web/__init__.py`, 2 new Python modules, 2 new test files, 7 modified
files, `docs/screenshots/{overview,agent,refusals}.png` untracked, deleted `src/agent_registry/ui.py`.

**If** any file referenced below is missing, stop and reconcile before continuing — the plan assumes
the browser-tested implementation.

---

## Task 1: Refresh the OpenAPI snapshot (the new endpoints break the snapshot test)

**Objective:** `docs/openapi.json` matches the four new GET routes.

**Files:** `docs/openapi.json` (regenerated), `tests/test_openapi.py` (unchanged, must go green).

```bash
cd ~/projects/agentic-framework
uv run pytest tests/test_openapi.py -q -p no:warnings
```
Expected now: **FAIL** — the snapshot lacks `/v1/agents/{tenant}/{name}` and the three sub-resources.

```bash
uv run python - <<'EOF'
import json
from pathlib import Path
from agent_registry.api.app import app
Path("docs/openapi.json").write_text(
    json.dumps(app.openapi(), indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
)
print("openapi snapshot yenilendi")
EOF
uv run pytest tests/test_openapi.py -q -p no:warnings
```
Expected: `1 passed`.

```bash
git add docs/openapi.json
```

---

## Task 2: Full static analysis + suite

**Objective:** prove nothing else regressed; get the real test count (expect ~418).

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy src/agent_registry
uv run pytest -p no:warnings
```
Expected: `All checks passed!`, `NNN files already formatted`, `Success: no issues found in NN source
files`, `418 passed, 6 skipped` (408 before this work + 7 `test_inspect` + 3 `test_ui`).

Common failure and fix, in this order:
- `I001` import order in `api/app.py` after adding `routes_inspect` → `uv run ruff check --fix .`
- an unformatted python block inside Markdown if the README section gains code → `uv run ruff format .`

Do **not** commit yet; Tasks 3–5 add docs that also need to pass these.

---

## Task 3: Packaging — prove `/ui` survives `pip install`

**Objective:** the static assets are inside the wheel, and a fresh install serves the page. Hatchling
usually includes everything under `packages = ["src/agent_registry"]`, but "usually" is not evidence.

**Files:** `pyproject.toml` (only if the assets are missing), `tests/test_ui.py`.

**Step 1 — build and inspect the wheel**

```bash
cd ~/projects/agentic-framework
rm -rf dist && uv build --no-sources
python - <<'EOF'
import zipfile, glob
wheel = sorted(glob.glob("dist/*.whl"))[-1]
names = zipfile.ZipFile(wheel).namelist()
web = [n for n in names if "/web/" in n]
print(wheel); print("\n".join(web) or "MISSING: no web assets in wheel")
EOF
```
Expected: four entries — `agent_registry/web/__init__.py`, `index.html`, `app.js`, `style.css`.

**Step 2 — if missing,** add to `pyproject.toml`:

```toml
[tool.hatch.build.targets.wheel]
packages = ["src/agent_registry"]
artifacts = ["src/agent_registry/web/*.html", "src/agent_registry/web/*.js", "src/agent_registry/web/*.css"]
```
then rebuild and re-run step 1.

**Step 3 — make the guarantee a test, not a habit**

Add to `tests/test_ui.py`:

```python
def test_the_web_assets_live_inside_the_package():
    """Statik dosyalar paketin içinde olmalı; aksi hâlde kurulumdan sonra /ui 500 verir."""
    from agent_registry.web import WEB_DIR

    for name in ("index.html", "app.js", "style.css"):
        assert (WEB_DIR / name).is_file(), name
```

Run: `uv run pytest tests/test_ui.py -q -p no:warnings` → `4 passed`.

Commit boundary (after Task 5, together with docs) or here if you prefer smaller commits:
`git add pyproject.toml tests/test_ui.py`.

---

## Task 4: README — the UI gets a section that answers "why would I open it"

**Objective:** a reader of the README learns the UI exists, what question each screen answers, and what
it deliberately cannot do. Same voice as the rest of the README: question first, feature second.

**Files:** `README.md` (new `### The UI` subsection, after `### Endpoints`, before `### Runtime side`).

Content to write (adapt, do not paste blindly):

~~~markdown
### The UI — the four questions, on one page

`/ui` is a static page served by this same process. It has no build step, no dependency and no data of
its own: it calls the API with the key you paste, and keeps that key in the tab's session storage.

![Overview](docs/screenshots/overview.png)

| Screen | The question it answers |
|---|---|
| Overview | what exists in this tenant, what is live, what is frozen, what it costs |
| Agent detail | which version is active, what it may reach, what changed, who approved it |
| Frozen | what is stopped right now, why, and by whom — with the switch to lift it |
| Refusals | why a request was refused, field by field, from the stored decision record |
| Audit | what happened, in order, from the append-only ledger |
| Spend | cost per agent and per model, from the run attestations |

Read-only by design, with one exception: **freeze and unfreeze**, because during an incident the switch
belongs where the operator already is. That action needs a `security` key; every refusal (including a
wrong-role attempt) lands in the Refusals screen with its `decision_id`.

A `publisher` key can read agents, frozen state, refusals and spend; audit needs `security`.

![Agent detail](docs/screenshots/agent.png)
~~~

Keep the images at `docs/screenshots/*.png` and reference them relatively. Verify they render:
`grep -n "screenshots/" README.md`.

**Also update** the endpoints block with the four read routes, next to the existing lines:

```
GET  /v1/agents/{tenant}/{name}                agent summary: active version, scopes, freeze state
GET  /v1/agents/{tenant}/{name}/versions       versions, states, eval evidence
GET  /v1/agents/{tenant}/{name}/deployments    env/region → version, status
GET  /v1/agents/{tenant}/{name}/promotions     who requested, who approved, under which policy
```

Check: `grep -c "/v1/agents/{tenant}/{name}\"" README.md` → at least 1.

---

## Task 5: Docs consistency pass

**Objective:** nothing else in the docs claims the UI is read-only-and-nothing-else, or omits it.

**Files:** `README.md`, `docs/why-docket.md` (optional), `docs/adoption.md`.

- `docs/adoption.md` Stage 2: add one line — after the runtime resolves, "open `/ui` and confirm the
  version you just promoted is the one shown as active; if it is not, the promotion did not land."
- `docs/why-docket.md`: no change needed; do not pad it.
- Site (`agentic-framework-talk`): **out of scope for this plan.** The site is a talk, not a manual;
  revisit only if the user asks.

Verification: `grep -n "/ui" README.md docs/adoption.md` shows both.

---

## Task 6: Commit, push, watch CI

**Objective:** land it in three reviewable commits, not one.

```bash
cd ~/projects/agentic-framework
git add src/agent_registry/service/inspect.py src/agent_registry/api/routes_inspect.py \
        src/agent_registry/api/app.py src/agent_registry/api/routes_core.py \
        src/agent_registry/service/__init__.py src/agent_registry/store \
        tests/test_inspect.py docs/openapi.json
git commit -m "feat(api): read endpoints for one agent — detail, versions, deployments, promotions

the UI (and any CLI) needs a single call that answers 'what is this agent right now';
each endpoint keeps the publisher/security role check and the tenant boundary"

git add src/agent_registry/web tests/test_ui.py src/agent_registry/ui.py pyproject.toml
git commit -m "feat(ui): replace the inventory shell with a real registry UI at /ui

no build step and no dependencies: the page calls the API with the operator's key.
overview, agent detail, frozen, refusals, audit, spend; the only write action is
freeze/unfreeze, because that is the one thing an operator needs during an incident"

git add README.md docs/adoption.md docs/screenshots
git commit -m "docs: the UI, the four questions it answers, and what it refuses to do"

git push
sleep 150 && gh run list -L1 --json conclusion --jq '.[0].conclusion // "running"'
```
Expected: `success`. If the run fails, read `gh run view <id> --log-failed` — the two likely causes are
ruff format inside a Markdown code block, and the openapi snapshot (Task 1).

---

## Task 7: Close the loop with the operator

**Objective:** hand over something they can look at, not a description.

1. `docker compose up -d --build` (or `uv run docket serve --port 8100` with the dev keys) and open
   `/ui` in a browser once more — after the commit, not before, to prove the committed tree works.
2. Freeze and unfreeze one agent from the UI, and confirm the refusals screen recorded nothing
   unexpected.
3. Send the three screenshots (`overview.png`, `agent.png`, `refusals.png`) with a one-paragraph note:
   what to click first, which key each screen needs, and the one deliberate write action.

---

## Out of scope (decided, not forgotten)

- **Deploy/rollback buttons.** Promotion is a CI concern; a button in the UI would invite promoting a
  version whose evidence the operator cannot see in full. Revisit only with a "show the gate result
  first" design.
- **Live updates (SSE/websockets).** Polling on navigation is enough at this scale; SSE adds a second
  realtime path to secure and test.
- **Path-prefix support.** The page references `/ui/*` absolutely, so mounting the app under
  `/registry` breaks assets. If that is ever needed: set `root_path` and switch to relative URLs with a
  `<base href>`.
- **Mobile-optimised write flows.** Freeze from a phone works (tested at 390 px), but the reason dialog
  is the only write surface on purpose.

## Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| Wheel ships without `web/` | `/ui` 500s on a fresh install, tests still pass in the repo | Task 3 builds the wheel and asserts the files; adds a test |
| Snapshot drift | `test_openapi` fails on the next unrelated PR | Task 1 regenerates before commit |
| Screenshot weight | PNGs bloat the repo | Three files, ≤ 200 KB each; downscale if larger (`pngquant --quality=65-80`) |
| Keys in screenshots | a token in a PNG is a leaked token | Screenshots captured after connect show no key field; re-capture if the gate is open |
| Browser caching masks a fix | local debugging lies (seen in this session: stale `app.js`) | Use `?v=N` when re-testing locally |

## Definition of done

- [x] `uv run pytest -p no:warnings` → **417 passed, 6 skipped** (408 + 7 `test_inspect` + 5 `test_ui`;
      the three old shell tests were replaced, not added to, so the plan's estimate of 418 was one high)
- [x] `ruff check`, `ruff format --check`, `mypy src/agent_registry` clean (62 source files)
- [x] `dist/*.whl` contains `agent_registry/web/{index.html,app.js,style.css}` — checked by unzipping the
      wheel and importing `agent_registry.web` from the extracted tree, not just by listing the archive
- [x] README has the UI section, the four read endpoints, and working image links
- [x] Three commits pushed (`d02b03a` api, `55c4fc9` ui, `3043a11` docs); CI `success`
- [x] `/ui` driven once from the committed tree: overview → agent detail → freeze → frozen page →
      unfreeze → refusals (12 rows)
