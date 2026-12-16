# Automated Fraud Investigation Report Generator (PoC)

A local proof of concept (PoC) that helps a bank's fraud analyst write investigation reports faster, **without trusting the AI blindly**.

When the bank's fraud system raises an alert, this app:
1. collects the evidence for **that one case** (transactions, KYC/AML data, device/IP/location data, audit logs),
2. builds a **timeline** of events,
3. asks an AI model (Google Gemini) to draft an **investigation report in a fixed template**,
4. **checks every fact in the draft with plain Python code** against the real data, and sends exact errors back to the AI to fix (up to 3 tries),
5. lets a **human analyst** review, edit, approve or reject, and then file and export the report.

> **The app does not detect fraud.** It only writes up an alert that already exists.
> **Nothing is filed without a human's approval.** A database rule enforces this.
> **All data is dummy data.** No real customer or bank data was used.

---

## The main idea: "don't trust, check" (loop engineering)

| Loop | What it does |
|---|---|
| **Loop A: report check loop** | The AI returns each statement as structured JSON with **source IDs** (e.g. `TXN-0603`). Python code (not the AI) runs **11 checks**: the source exists, numbers and totals are recalculated and match, dates/times match, the timeline is in order, only this case's data is used, names/IDs match exactly, all sections are present, "data not available" is used only where data is really missing, guidelines are not used as evidence, and nothing is copied from past reports. If a check fails, the **exact error** goes back to the AI. **Max 3 tries**, then the report is flagged **"needs manual attention"**. It never guesses to pass a check. |
| **Loop B: analyst feedback loop** | Every edit and rejection is saved with **what changed and why** (before, after, category, reason, analyst, time). This is used to improve prompts, templates and checks. **No model training.** |
| **Build loop: testing** | 8 dummy cases, including deliberately broken ones, plus **352 automatic tests**. The tests never call the real AI. |

---

## How it works (step by step)

| # | Step | Main file(s) |
|---|---|---|
| 1 | Alerts and case data are stored in SQLite (dummy data) | `app/db_setup.py`, `app/load_dummy_data.py` |
| 2 | The analyst logs in and picks an open alert | `app/web.py`, `app/users.py` |
| 3 | Evidence is collected with **SQL queries filtered by alert ID** | `app/collector.py` |
| 4 | A timeline is built, sorted by time | `app/timeline.py` |
| 5 | Matching **guidelines and past-report wording** are found (ChromaDB, wording only, never facts) | `app/vector_store.py` |
| 6 | The prompt is built and sent to Gemini (the **only** file that calls the AI) | `app/prompt_builder.py`, `app/model_client.py` |
| 7 | The draft's claims are checked; errors go back to the AI (max 3 tries) | `app/loop.py`, `checks/report_checks.py` |
| 8 | Every try is saved (reports + loop_runs tables, `runs/` folder) | `app/loop.py`, `app/generator.py` |
| 9 | The analyst reviews: edit with a reason, re-check edits, approve or reject, and sees **why** a report failed or was rejected | `app/web.py`, `checks/edit_checks.py`, `checks/check_explanations.py` |
| 10 | Approval lock: SQLite triggers refuse "filed" without an approved report | `app/db_setup.py` |
| 11 | Export the full report or a 2-page note as **PDF or Word** | `app/exporter.py`, `app/short_note.py` |
| 12 | Metrics page and audit log | `app/metrics.py`, `app/audit.py` |

**The report template has 8 fixed sections:** 1. Case summary, 2. Customer profile and KYC status, 3. Timeline of suspicious transactions, 4. Device, IP and location evidence, 5. AML flags and earlier alerts, 6. Findings and risk rating, 7. Recommended action, 8. Evidence references.

The AI only **suggests** a risk rating and action. The analyst chooses the final ones.

---

## Tech stack

| Part | Technology |
|---|---|
| Language | Python 3.10 (Windows, PowerShell) |
| Web app | Flask 3.0.3 with Jinja2 HTML templates, plain HTML/CSS/JavaScript |
| Database | SQLite (one local file), with triggers for the approval rule |
| AI model | Google Gemini via REST API, temperature 0, JSON output. Set today: `gemini-3.5-flash`, backup `gemini-3.5-flash-lite`. Most real test runs used `gemini-3.6-flash`. The model is chosen in `.env`, so no code changes to switch |
| Offline mode | A rule-based fake model (`app/fake_model.py`) for demos and tests, with no API key needed |
| Guidance search | ChromaDB 0.6.3 with local `all-MiniLM-L6-v2` embeddings |
| Export | reportlab (PDF), python-docx (Word) |
| Tests | pytest |

---

## Security and control features I built

- **Login with 3 roles:** analyst (does the work), compliance head (read-only + metrics), admin (read-only + metrics + audit log). Passwords are stored hashed.
- **CSRF tokens** on every form; a request without the right token is refused.
- **The server checks every role**, not just the buttons on the page (wrong role → 403).
- **The approval lock is in the database** (SQLite triggers), so even a bug in the code can't file an unapproved report.
- **Audit log:** who did what and when (logins, generation, edits, approvals, rejections, filing, exports).
- **The API key lives only in `.env`**, which is never saved to Git. Error messages never show the key.
- **Safe display:** HTML entered by users (e.g. `<script>` in a reason) is shown as text, not run.
- Reports are made **only for open alerts**, and only one run at a time per alert.

---

## What I did, step by step

| Step | What was built |
|---|---|
| 1–2 | Requirements, design, report template, JSON claim format, screen sketches |
| 3 | SQLite database (8 tables at first) and 8 dummy cases: 5 normal (stolen phone, phishing, account takeover, card-not-present, mule) and 3 deliberately broken (missing data, mis-total trap, look-alike customer), each with an answer-key file |
| 4 | Evidence collector (SQL by alert ID) and timeline builder |
| 5 | Single AI-call file for Gemini, prompt builder, report generator |
| 6 | The 9 first checks and the 3-try retry loop (Loop A), plus a fake model for offline runs |
| 7 | Web app: login and roles, alert list, review screen, edit/approve/reject/file, analyst feedback (Loop B), audit log, CSRF tokens |
| 8 | Metrics page; PDF and Word export with a "DRAFT - NOT APPROVED" mark; 2-page note |
| 9 | ChromaDB for 4 fake guidelines and 3 fake past reports, plus 2 new checks (11 in total) |
| 10 | Documentation brought up to the as-built state |
| 11 | **Testing phase:** structured test cycles, real Gemini runs, compliance walk-through, backup model, clearer errors, offline demo mode |
| 8A | Case page, safer Generate button, search and filters, role links, admin audit-log page, "filed" rule in the database |
| 8B | Reports only for open alerts |
| 8C | Showing the analyst **why** a report failed or was rejected (plain-words reasons) |

The full dated history is in [`docs/00-progress-log.md`](docs/00-progress-log.md).

---

## Results

- **Automatic tests:** 352 passed. They cover all 10 kinds of planted mistake, caught in all 8 cases through the whole loop.
- **Real Gemini runs (main test batch):** all 10 runs that completed **passed all 11 checks** and matched the expected facts. The checks caught and fixed first-draft mistakes (most often name/ID mismatches): the first draft failed 80% of the time, the average was 1.9 tries, and about 103 s per report. Other runs were stopped by Google's free-tier limits or server overload; these are recorded honestly as errors.
- **Security and flow test against the running app:** 19/19 passed.
- **Compliance-head walk-through:** every page, report and export checked, and all analyst-only actions refused for other roles.
- **Metrics page:** the numbers match a count done by hand.

Details are in [`docs/04-testing.md`](docs/04-testing.md).

---

## How to run it (Windows PowerShell)

```powershell
# 1. Create the virtual environment and install the libraries
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt

# 2. Create your settings file, then open .env and add your own Gemini key
Copy-Item .env.example .env

# 3. Create the database and load the dummy data
.\.venv\Scripts\python app/load_dummy_data.py

# 4. (Optional) Build the guidance store (first time downloads an ~80 MB model)
.\.venv\Scripts\python app/ingest_knowledge.py

# 5. Start the web app: http://127.0.0.1:5000
.\.venv\Scripts\python app/web.py

# Demo without any API key (uses the fake rule-based model):
$env:MODEL_PROVIDER="offline"; .\.venv\Scripts\python app/web.py

# Run the tests (they never call the real AI)
.\.venv\Scripts\python -m pytest
```

**Demo logins** (dummy users created by the loader, local use only):

| User | Password | Role |
|---|---|---|
| `analyst1` | `demo-analyst-1` | Analyst |
| `compliance1` | `demo-compliance-1` | Compliance head |
| `admin1` | `demo-admin-1` | Admin |

Useful command-line tools:
```powershell
.\.venv\Scripts\python app/run_collector.py A-1001                  # evidence + timeline for one alert
.\.venv\Scripts\python app/run_loop.py A-1001 --offline --tamper    # see the checks catch a planted mistake
.\.venv\Scripts\python app/show_feedback.py                         # what analysts keep correcting
.\.venv\Scripts\python app/search_guidance_demo.py "when must a case be reported"
```

---

## Folder map

| Folder | What is in it |
|---|---|
| `app/` | Main Python code: Flask app, SQL queries, the single AI-call file, loop, export, metrics |
| `app/templates/` | HTML web pages (not the report template) |
| `app/static/` | CSS and JavaScript |
| `checks/` | The Python checks for Loop A, the edit re-checks and plain-words explanations |
| `report_template/` | The fixed report template (8 sections), the 2-page note rules, the report layout |
| `prompts/` | The instructions sent to the AI (report prompt and fix prompt) |
| `data/cases/`, `data/expected/` | Dummy cases and their answer keys |
| `data/knowledge/` | Fake guidelines (GL-01…04) and past reports (PR-01…03), wording only |
| `tests/` | Automatic tests, including deliberately broken cases, and Phase 4 test scripts |
| `test_results/` | Saved outputs of the testing phase |
| `docs/` | One document per project phase (see below) |

Not in Git (created on your computer): `.env` (your API key), `.venv/`, `data/fraud_poc.db`, `data/backups/`, `data/chroma/`, `runs/`.

---

## Documentation (SDLC phases)

| File | What it covers |
|---|---|
| [`docs/00-progress-log.md`](docs/00-progress-log.md) | Short dated entry for every finished step |
| [`docs/01-requirements.md`](docs/01-requirements.md) | What the app must do, with a status for each requirement |
| [`docs/02-design.md`](docs/02-design.md) | As-built design: flow, tables, claim format, checks, screens |
| [`docs/03-development.md`](docs/03-development.md) | How each part was built, why, and how to run it |
| [`docs/04-testing.md`](docs/04-testing.md) | Test plan, test cycles, real-model results, fixes |
| [`docs/05-deployment.md`](docs/05-deployment.md), [`docs/06-maintenance.md`](docs/06-maintenance.md) | Not started (the app runs locally only) |

Each phase document uses the same headings: what the phase is, what was done, why, files, how the loops are used, how to run it, a glossary, and what comes next.
