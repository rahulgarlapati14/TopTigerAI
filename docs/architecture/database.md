# Database and storage

`app/db.py` selects PostgreSQL under Docker Compose and SQLite for local Python development. Database records contain session state, lease metadata, and structured results. The API and worker share a private volume for video files.

The session token authorizes status and deletion. Explicit deletion removes the session and its video. The cloud worker also expires old pilot data. If agent workflows gain multiple steps, store step status and attempt counts with the run so the UI can report progress and the worker can recover after interruption.
