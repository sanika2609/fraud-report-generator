# CLAUDE.md — Project context and rules

Read this file at the start of every session. It holds the full context and the rules for this project.

## Project
**Automated Fraud Investigation Report Generator** — a local proof of concept (PoC) for a bank.

The user is a fresher. They build this step by step with Claude and must understand everything we do. Explain every new file, term and decision in plain words.

## What the app does
- The bank's fraud system raises an alert. The app then gathers the evidence for **that one case**: transactions, KYC/AML data, device/IP/location data and audit logs.
- It builds a **timeline** of events.
- It drafts an **investigation report** in a **fixed template**.
- A **human analyst** reviews, edits, approves and files the report. **Nothing is filed without approval.**
- The app does **NOT** detect fraud.

## Loop engineering (core design)
1. **Report check loop**
   - The model returns each claim as structured JSON with source IDs.
   - Normal Python code (not the model) checks every claim against the original data:
     - the source ID exists
     - numbers and totals are recalculated and match
     - dates and times match
     - the timeline is in order
     - only this case's data is used
     - names and IDs match exactly
     - all template sections are present
   - If a check fails, the exact error goes back to the model so it can fix it.
   - **Maximum 3 tries.** After that the report is flagged **"needs manual attention"**.
   - Never guess to pass a check.
2. **Analyst feedback loop**: save what the analyst changed and why. This feedback improves templates, instructions (prompts) and checks only. **No model training.**
3. **Build loop**: test with dummy cases, including deliberately broken ones, and measure the results.

## Tech stack
- Windows (PowerShell), Python 3.10
- Flask (web app), SQLite (database), plain HTML/CSS/JS
- Gemini as the model. **Keep the model call in one file** so the model can be swapped.
- ChromaDB **later**, only for guidelines and past reports.
- Case data (transactions, KYC/AML, devices, logs) is fetched with **SQL queries filtered by alert ID**.
- Local only, no deployment to servers.

## SDLC phases
1 Requirements → 2 Design → 3 Development → 4 Testing → 5 Deployment → 6 Maintenance.
Current phase: see `docs/00-progress-log.md` (Step 1 was done during phase 2, Design).

## Documentation rule (very important)
`docs/` holds one markdown file per phase:
`01-requirements.md`, `02-design.md`, `03-development.md`, `04-testing.md`, `05-deployment.md`, `06-maintenance.md`,
plus `00-progress-log.md`, which gets a short dated entry for every finished step.

Every phase file is written in simple everyday English and uses these headings:
1. What this phase is (2-3 lines, plain words)
2. What we did in this project (step by step)
3. Why we did it this way
4. Files created or changed (file name + one line on what it does)
5. How the loop engineering is used in this phase
6. How to run or test it (exact PowerShell commands)
7. Words I should know (small glossary of any technical terms used)
8. What comes next

**After finishing ANY step, update the matching phase file AND the progress log BEFORE saying the step is done. Never skip this.** Avoid heavy jargon unless you explain it.

## Working rules for Claude
- Work in small steps. Do only the step asked for, then stop and say what to run to test it.
- **Before writing anything, show the plan and wait for the user's OK.**
- Use simple, readable code with short comments. Explain each new file in plain words.
- Keep the **report template** (`report_template/`) and the **checks** (`checks/`) in separate files from the main code (`app/`).
- **Do not invent bank data.** Use dummy data only.
- Give commands in PowerShell syntax. Run Python with the project's virtual environment: `.\.venv\Scripts\python` (libraries are installed only there).
- Never read, print or ask for the contents of `.env` (it holds the user's API key). Tests must never call the real model.

## Folder map
- `app/` — main Python code (Flask app, SQL queries, the single model-call file)
- `app/templates/` — HTML **web pages** (not the report template)
- `app/static/` — CSS and JavaScript
- `report_template/` — the fixed investigation **report** template
- `checks/` — Python checks for the report check loop
- `prompts/` — instructions sent to the model
- `data/` — SQLite database file and dummy data
- `tests/` — test cases, including deliberately broken ones
- `data/knowledge/` — fake guidelines (GL-..) and past reports (PR-..) for ChromaDB (wording/structure only, never case facts)
- `data/chroma/` — the ChromaDB store (generated, not in git). ALL ChromaDB code stays in `app/vector_store.py`.
- `docs/` — SDLC phase docs and progress log
