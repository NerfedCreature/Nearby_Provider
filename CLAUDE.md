# Nearby Provider

Full plan and specification: `plan.md`.

## What the app does
Directory of local service providers in Bangladesh. Current work: desktop landing page only.

## Stack
Django 5.2, Django templates, plain CSS. No React. Keep code simple (learning project).

## Layout
- `backend/`: Django (`manage.py`, `config/`)
- `frontend/`: `templates/` and `static/`

## Commands (PowerShell, from project root)
    .venv\Scripts\activate
    pip install -r backend\requirements.txt
    $env:DEBUG="1"
    python backend\manage.py runserver

## Git
- **Never add a `Co-Authored-By` line or any Claude attribution** to commits or pull requests.
- Commit or push only when asked.
- GitHub repo stays private for now.

## Goal
Deploy for public welfare. Launch order is in `plan.md`, "Goal and launch".

## Rules that must never break
See the section with this name in `plan.md`.
