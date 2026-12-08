# Requirements, Sprints & Tests Tracker (CENG413 · Group 34)

Stateless Flask + SQLAlchemy application built incrementally for VibeHub.

## Local Run & Tests

```bash
PYTHONPATH=. ../ceng413-project/.venv/bin/pytest -v
PORT=8082 ../ceng413-project/.venv/bin/gunicorn --bind 127.0.0.1:8082 --workers 2 --graceful-timeout 20 app:app
```
