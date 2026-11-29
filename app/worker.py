"""Leased processing worker with Prometheus metrics on port 9101."""
import os
import time
from datetime import datetime, timedelta, timezone

from prometheus_client import start_http_server

from .db import UPLOAD_DIR, connection
from .main import process_one


def expire_pilot_data(hours: int):
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    with connection() as con:
        con.execute('''UPDATE sessions SET video_path=NULL, video_bytes=NULL WHERE
            updated_at < ? AND member_id IS NOT NULL AND status='completed' AND video_path IS NOT NULL''',
                    (cutoff.isoformat(),))
        con.execute('''DELETE FROM sessions WHERE updated_at < ?
            AND (member_id IS NULL OR status<>'completed')''', (cutoff.isoformat(),))
    for path in UPLOAD_DIR.iterdir():
        try:
            if path.is_file() and path.stat().st_mtime < cutoff.timestamp():
                path.unlink(missing_ok=True)
        except FileNotFoundError:
            # A client or another worker may already have deleted the upload.
            continue


if __name__ == '__main__':
    port = int(os.environ.get('TOPTIGER_WORKER_METRICS_PORT', '9101'))
    retention_hours = int(os.environ.get('TOPTIGER_PILOT_RETENTION_HOURS', '0'))
    start_http_server(port)
    print(f'TopTigerAI worker started; metrics on :{port}/metrics', flush=True)
    next_cleanup = 0
    while True:
        if retention_hours > 0 and time.monotonic() >= next_cleanup:
            expire_pilot_data(retention_hours)
            next_cleanup = time.monotonic() + 300
        if not process_one():
            time.sleep(1)
