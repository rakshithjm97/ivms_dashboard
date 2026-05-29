# Backend Runbook

This runbook lists the correct commands for common backend tasks.

## Working Directory Options

### Option A: Run from repo root (`ivms3`)

```powershell
# start backend
python backend/app.py

# run alembic migrations
alembic -c backend/alembic.ini upgrade head

# run backend tests
pytest -q backend/tests
```

### Option B: Run from backend folder (`ivms3/backend`)

```powershell
# start backend
python app.py

# run alembic migrations
alembic -c alembic.ini upgrade head

# run backend tests
pytest -q tests
```

## Common Path Mistakes

- If your prompt is already in `backend`, do not prefix with `backend/...`.
  - Wrong: `alembic -c backend/alembic.ini upgrade head`
  - Right: `alembic -c alembic.ini upgrade head`
- If your prompt is already in `backend`, test path is `tests`, not `backend/tests`.

## Environment Notes

- Set `JWT_SECRET_KEY` in `backend/.env` for non-dev use.
- Flask-Limiter currently uses in-memory storage unless you configure a backend (Redis recommended in production).
