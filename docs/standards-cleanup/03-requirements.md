# Step 3: Requirements

Branch: `standards-requirements`

## Decisions this step reads

Decision 19 (package versions) and decision 20 (the unpinned second-level packages), from `docs/standards-cleanup/README.md`. Stop if either is blank.

## Background

Measured on 2026-10-20.

- `requirements.txt` pins its 6 top-level packages with `==` (Flask 3.0.3, python-dotenv 1.0.1, gunicorn 22.0.0, Authlib 1.8.0, anthropic 1.2.0, requests 2.32.3). Both server venvs run exactly those, plus 28 second-level packages that nothing pins (Werkzeug 3.1.8, Jinja2 3.1.6, cryptography 50.0.1, pydantic 2.13.5, httpx2 2.12.0, and others). The two server venvs match each other.
- `pip-audit -r requirements.txt` reports 4 known vulnerabilities in 3 packages:

| Package | Pinned | ID | Fixed in |
|---|---|---|---|
| Flask | 3.0.3 | PYSEC-2026-2151 | 3.1.3 |
| python-dotenv | 1.0.1 | PYSEC-2026-2270 | 1.2.2 |
| requests | 2.32.3 | PYSEC-2026-1872 | 2.32.4 |
| requests | 2.32.3 | PYSEC-2026-2275 | 2.33.0 |

  Flask's fix is a minor-version move (3.0 to 3.1), so it is the one to test hardest.
- The test tools (`pytest` 9.1.1, `playwright` 1.62.0) are installed locally but listed nowhere, so a fresh clone cannot run the suite.
- The local venv was copied from an old "Google Map Recommender" project. 11 scripts in `venv/bin/`, `pip` among them, still point at that folder's interpreter, which no longer exists, so `venv/bin/pip` fails and only `venv/bin/python3 -m pip` works. gunicorn is not installed locally. The local venv runs Python 3.11.5, and both servers run 3.11.0rc1.
- No file is vendored. Leaflet 1.9.4 loads from cdnjs, so there is no `VENDORED.md` to write, and step 10's policy names the host instead.
- Every import is covered by a requirement, and every requirement is imported or run (gunicorn by systemd). Recheck this after step F7, which moves code.
- Each staging restart logs a traceback as gunicorn 22.0.0 shuts down: `RuntimeError: reentrant call inside <_io.BufferedWriter name='.../logs/error.log'>`, raised when the child-exit signal handler logs "Worker was sent SIGTERM!" while the main loop is already writing that file. The new process boots cleanly each time, and production logged none in the 7 days to 2026-10-22. Found during step F1's staging deploy.

## The changes

1. Per decision 19a, raise Flask to 3.1.3, python-dotenv to 1.2.2, and requests to 2.33.0, and nothing else, run the suite and the browser test, and read Flask's 3.1 changelog for anything this app uses.
2. Add `requirements-dev.txt` with `-r requirements.txt`, `pytest`, `playwright`, and `pip-audit`, each pinned.
3. Per decision 20a, add `constraints.txt` pinned to the versions production runs (bumped where step 1 bumped them), and install with `-c constraints.txt` locally and on both servers, as AI Timeline's step 3B did.
4. Rebuild the local venv from the pinned files on the python.org 3.11 interpreter, per `~/.claude/rules/coding/dropbox-sync-hygiene.md`'s recovery section, and set `com.dropbox.ignored` on the new `venv` right after creating it. This fixes the dead "Google Map Recommender" paths.
5. Add a test that every line in `requirements.txt` and `requirements-dev.txt` is pinned with `==`, and a `pip-audit` command in the README's common commands.
6. Read gunicorn's changelog for a fix to the shutdown traceback above. If a release past 22.0.0 fixes it without other changes this app would feel, bring it to Annie as a decision rather than bumping it under decision 19a, which covers only what `pip-audit` names.
7. On both servers, `scripts/deploy.py` does not install packages, so after the deploy run `venv/bin/python3 -m pip install -r requirements.txt -c constraints.txt` in each checkout and restart through `scripts/deploy.py` again. A server package change gets a row in the PCI change log.

The samples are `requirements.txt` (the pins) and the new pin test in `tests/`.

## Done when

Every line is pinned, `pip-audit -r requirements.txt` reports nothing, `venv/bin/pip --version` works locally, and the suite and browser test pass on the rebuilt venv. Every file the step changed passes `check_format.py` and `check_style.py`.

## Rollback

Revert the merge commit, then reinstall the old pins on each server with `venv/bin/python3 -m pip install -r requirements.txt` and restart through `scripts/deploy.py`.

## Paste-ready prompt: build and stage

```
Run step 3 (requirements) of the Treks and the City standards cleanup,
following docs/standards-cleanup/03-requirements.md exactly. Read
docs/standards-cleanup/README.md and
~/.claude/rules/coding/dropbox-sync-hygiene.md first. Decisions 19 and
20 apply; stop if either is blank.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Confirm step F7 is merged and live (marked done in the README). Branch
   off an up-to-date main as standards-requirements. Never work on main.
2. Run venv/bin/python3 -m pytest and venv/bin/python3 -m pytest -m browser
   and confirm both pass before any change. Run pip-audit and report it.
3. Sample-file review gate (requirements): apply decision 19 to
   requirements.txt and add requirements-dev.txt, then constraints.txt per
   decision 20. Give me a clickable link to each, a short
   summary, and the git diff command, then STOP until I approve.
4. Rebuild the local venv from the pinned files per the step file, and
   set com.dropbox.ignored on the new venv right away. Confirm
   venv/bin/pip --version works.
5. Sample-file review gate (Python): add the pin test. Give me a
   clickable link, a short summary, and the git diff command, then STOP
   until I approve.
6. Run the full suite and the browser test on the rebuilt venv, pip-audit
   (nothing reported), and check_format.py and check_style.py on every
   changed file, each gated on its exit code.
7. Push, and deploy the branch to staging with
   venv/bin/python3 scripts/deploy.py staging --branch standards-requirements
   (never by hand). Then install the new pins in the staging checkout,
   restart through scripts/deploy.py again, and run the staging health
   check from the README against 127.0.0.1:8027. Write the PCI change-log
   row for the staging package change into the Google Sheet.
8. Report what you verified and how, and STOP. Do not merge to main or
   touch production until I say so.

When you stop, offer the ship-to-production prompt at the bottom of
docs/standards-cleanup/03-requirements.md as a lettered to-do, rather
than pasting it.
```

## Paste-ready prompt: ship to production

Paste this once you are happy with the step 3 report. It needs no edits.

```
Ship step 3 (requirements) of the Treks and the City standards cleanup to
production, following docs/standards-cleanup/03-requirements.md and the
rules in docs/standards-cleanup/README.md. This is my go-ahead for step 3
only.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Run venv/bin/python3 -m pytest on standards-requirements and confirm it
   passes, gating on the exit code.
2. Merge standards-requirements to main and push.
3. Deploy with venv/bin/python3 scripts/deploy.py production, then in
   ~/apps/treks-and-the-city run
   venv/bin/python3 -m pip install -r requirements.txt -c constraints.txt,
   deploy again with venv/bin/python3 scripts/deploy.py production, and run
   the production health check from the README against 127.0.0.1:8028.
   Confirm pip freeze there matches constraints.txt.
4. Write the PCI change-log row for the production package change into the
   Google Sheet, and read it back.
5. Switch staging back to main with
   venv/bin/python3 scripts/deploy.py staging.
6. Mark step 3 done in docs/standards-cleanup/README.md with today's date
   and the merge commit, commit, and push to main.
7. Tell me the next step is step 4, whose prompt is at the bottom of
   docs/standards-cleanup/04-root-files.md.
```
