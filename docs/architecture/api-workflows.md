# API and workflows

`app/main.py` exposes session creation, upload, status, and deletion. It also handles claiming and finalizing jobs. `app/worker.py` runs the processing loop and pilot retention.

Keep the session endpoints stable as orchestration evolves. The first agent workflow can add a bounded feedback decision after pose extraction. Give that step an input schema, a timeout, and a clear fallback. Preserve pose observations when inference fails. The current API returns the job status and final result.
