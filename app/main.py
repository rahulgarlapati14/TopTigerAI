"""TopTigerAI: local demo API. Not production-ready for real gyms."""
import os
import hmac
import secrets
import subprocess
from datetime import datetime, timezone
import time
import json
import logging
import threading
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, UploadFile, Header, Depends, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response, FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
from .db import connection, columns, UPLOAD_DIR, IS_POSTGRES
from . import giveaways, gym, member_auth, review_push, store
from .telemetry import configure_error_reporting, observe_request
from .telemetry import SESSION_COUNTS, JOBS_CLAIMED, JOBS_SUCCEEDED, JOBS_RETRIED, JOBS_FAILED, PROCESSING_SECONDS

ROOT = Path(__file__).resolve().parent.parent
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_ROUND_UPLOAD_BYTES = 250 * 1024 * 1024
STATION_ID = os.environ.get('TOPTIGER_STATION_ID', 'demo-station')
PILOT_AUTH_KEY = os.environ.get('TOPTIGER_PILOT_AUTH_KEY', '')
PILOT_COOKIE = 'toptiger_pilot'
PILOT_COOKIE_SECONDS = 8 * 60 * 60
PUBLIC_MVP = os.getenv('TOPTIGER_PUBLIC_MVP') == '1'
PUBLIC_GYM = os.getenv('TOPTIGER_RELEASE_GYM') == '1'

configure_error_reporting()
app = FastAPI(title='TopTigerAI', version='0.1.0',
              docs_url=None if PUBLIC_MVP else '/docs',
              redoc_url=None if PUBLIC_MVP else '/redoc',
              openapi_url=None if PUBLIC_MVP else '/openapi.json')
app.mount('/static', StaticFiles(directory=str(ROOT / 'static')), name='static')
app.include_router(member_auth.router)
app.include_router(review_push.router)
app.include_router(gym.router)
app.include_router(store.router)
app.include_router(giveaways.router)


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def init_db():
    with connection() as con:
        if IS_POSTGRES:
            # API and worker may start together against a fresh database.
            con.execute("SELECT pg_advisory_xact_lock(hashtext('toptigerai.sessions.schema'))")
        else:
            con.execute('BEGIN IMMEDIATE')
        member_auth.init_members(con)
        gym.init_gym(con)
        store.init_store(con)
        giveaways.init_giveaways(con)
        review_push.init_push(con)
        con.execute('''CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY,
            access_token TEXT NOT NULL,
            station_id TEXT NOT NULL,
            consent_at TEXT NOT NULL,
            status TEXT NOT NULL,
            video_path TEXT,
            video_bytes INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            result_json TEXT,
            lead_arm TEXT NOT NULL DEFAULT 'left',
            attempt_count INTEGER NOT NULL DEFAULT 0,
            next_attempt_at BIGINT NOT NULL DEFAULT 0,
            lease_until BIGINT NOT NULL DEFAULT 0,
            worker_id TEXT
        )''')
        existing = columns(con, 'sessions')
        additions = {
            'lead_arm': "TEXT NOT NULL DEFAULT 'left'",
            'attempt_count': 'INTEGER NOT NULL DEFAULT 0',
            'next_attempt_at': 'BIGINT NOT NULL DEFAULT 0',
            'lease_until': 'BIGINT NOT NULL DEFAULT 0',
            'worker_id': 'TEXT',
            'member_id': 'TEXT REFERENCES members(id)',
            'mode': "TEXT NOT NULL DEFAULT 'clip'",
            'coach_shared': 'INTEGER NOT NULL DEFAULT 0',
            'leaderboard_shared': 'INTEGER NOT NULL DEFAULT 0',
        }
        for name, ddl in additions.items():
            if name not in existing:
                con.execute(f'ALTER TABLE sessions ADD COLUMN {name} {ddl}')
        con.execute('CREATE INDEX IF NOT EXISTS sessions_member_created ON sessions(member_id, created_at)')
        con.execute('''CREATE TABLE IF NOT EXISTS review_notes (
            id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            coach_id TEXT NOT NULL REFERENCES members(id) ON DELETE CASCADE, time_seconds REAL NOT NULL,
            note TEXT NOT NULL, flagged INTEGER NOT NULL, created_at TEXT NOT NULL
        )''')
        con.execute('CREATE INDEX IF NOT EXISTS review_notes_session ON review_notes(session_id, created_at)')


init_db()


class SessionCreate(BaseModel):
    station_id: str = Field(min_length=1, max_length=100)
    consent: bool
    lead_arm: Literal['left', 'right'] = 'left'
    mode: Literal['clip', 'round'] = 'clip'
    share_with_coach: bool = False
    enter_leaderboard: bool = False


class ReviewNote(BaseModel):
    time_seconds: float = Field(ge=0, le=180)
    note: str = Field(min_length=1, max_length=500)
    flagged: bool = False


def find_session(session_id: str, token: str, member):
    with connection() as con:
        row = con.execute('SELECT * FROM sessions WHERE id=?', (session_id,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Session not found')
    if row['member_id'] is not None:
        if member is None or member['id'] != row['member_id']:
            raise HTTPException(404, 'Session not found')
    elif not secrets.compare_digest(row['access_token'], token):
        raise HTTPException(404, 'Session not found')
    return dict(row)


def session_credentials(x_session_token: str = Header(default=''), member=Depends(member_auth.find_member)):
    if member is None and not x_session_token:
        raise HTTPException(401, 'Sign in or provide a session token.')
    return x_session_token if x_session_token.isascii() else '', member


@app.get('/')
def home(request: Request):
    response = FileResponse(ROOT / 'static' / 'index.html')
    if PILOT_AUTH_KEY:
        if request.headers.get('X-TopTiger-Pilot') != 'verified':
            raise HTTPException(401, 'Pilot sign-in required')
        expires = str(int(time.time()) + PILOT_COOKIE_SECONDS)
        nonce = secrets.token_urlsafe(16)
        claim = f'{expires}.{nonce}'
        response.set_cookie(
            PILOT_COOKIE, f'{claim}.{pilot_signature(claim)}', max_age=PILOT_COOKIE_SECONDS,
            secure=True, httponly=True, samesite='strict',
        )
    return response


def pilot_signature(claim: str) -> str:
    return hmac.digest(PILOT_AUTH_KEY.encode(), ('pilot-cookie:' + claim).encode(), 'sha256').hex()


def valid_pilot_cookie(value: str) -> bool:
    expires, _, _ = value.partition('.')
    claim, _, signature = value.rpartition('.')
    return (
        expires.isascii() and expires.isdecimal() and len(expires) <= 12
        and int(expires) > time.time() and signature.isascii()
        and hmac.compare_digest(signature, pilot_signature(claim))
    )


@app.middleware('http')
async def require_pilot_auth(request: Request, call_next):
    path = request.url.path
    is_auth = path == '/api/auth' or path.startswith('/api/auth/')
    is_session = path == '/api/sessions' or path.startswith('/api/sessions/')
    if PUBLIC_MVP and is_session and request.method != 'DELETE':
        return JSONResponse({'detail': 'Video analysis is unavailable in this release.'}, 404,
                            headers={'Cache-Control': 'no-store'})
    if PUBLIC_MVP and not PUBLIC_GYM and path.startswith('/api/auth/gym/'):
        feature = path.removeprefix('/api/auth/gym/').split('/', 1)[0]
        if feature not in {'progress', 'program'}:
            return JSONResponse({'detail': 'Gym floor is unavailable in this release.'}, 404,
                                headers={'Cache-Control': 'no-store'})
    if PILOT_AUTH_KEY and (is_auth or is_session):
        if request.headers.get('X-TopTiger-Pilot') != 'verified' and not valid_pilot_cookie(
                request.cookies.get(PILOT_COOKIE, '')):
            return JSONResponse({'detail': 'Pilot sign-in required'}, 401)
    if (is_auth or (is_session and member_auth.COOKIE in request.cookies)) and not member_auth.secure_transport(
            request, bool(PILOT_AUTH_KEY)):
        return JSONResponse({'detail': 'Use HTTPS to access your account.'}, 403)
    if request.method not in ('GET', 'HEAD', 'OPTIONS') and (
            is_auth or (is_session and member_auth.COOKIE in request.cookies)):
        if request.headers.get(member_auth.REQUEST_HEADER) != '1' or request.headers.get('Sec-Fetch-Site') == 'cross-site':
            return JSONResponse({'detail': 'Request must come from the app.'}, 403)
    if is_auth and request.method in ('POST', 'PUT'):
        length = request.headers.get('Content-Length', '')
        limit = 192000 if path == '/api/auth/profile' and request.method == 'PUT' else 16384
        if length.isascii() and length.isdecimal() and (len(length) > 6 or int(length) > limit):
            return JSONResponse({'detail': 'Account request is too large.'}, 413)
    response = await call_next(request)
    if is_auth or is_session:
        response.headers['Cache-Control'] = 'no-store'
    return response


app.middleware('http')(observe_request)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    if request.url.path.startswith('/api/auth/'):
        return JSONResponse({'detail': 'Check the form fields and try again.'}, 422)
    return await request_validation_exception_handler(request, exc)


@app.get('/health')
def health():
    return {'status': 'ok'}


@app.get('/health/ready')
def readiness():
    with connection() as con:
        con.execute('SELECT 1').fetchone()
    return {'status': 'ready'}


@app.get('/api/auth/release')
def release_features():
    return {'analysis': not PUBLIC_MVP, 'gym': not PUBLIC_MVP or PUBLIC_GYM,
            'account_email': member_auth.email_available()}


@app.get('/push-worker.js', include_in_schema=False)
def push_worker():
    return FileResponse(ROOT / 'static' / 'push-worker.js', media_type='text/javascript',
                        headers={'Cache-Control': 'no-cache'})


@app.get('/metrics')
def metrics():
    with connection() as con:
        counts = {r['status']: r['n'] for r in con.execute('SELECT status, COUNT(*) AS n FROM sessions GROUP BY status').fetchall()}
    for state in ('created', 'queued', 'processing', 'completed', 'failed'):
        SESSION_COUNTS.labels(state=state).set(counts.get(state, 0))
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post('/api/sessions', status_code=201)
def create_session(body: SessionCreate, member=Depends(member_auth.find_member)):
    if member is None and os.environ.get('TOPTIGER_ALLOW_LEGACY_SESSIONS') != '1':
        raise HTTPException(401, 'Sign in to start a video review.')
    if body.station_id != STATION_ID:
        raise HTTPException(404, 'Unknown station')
    if body.consent is not True:
        raise HTTPException(422, 'Recording consent required')
    sid, token, now = str(uuid4()), secrets.token_urlsafe(32), utcnow()
    with connection() as con:
        con.execute('''INSERT INTO sessions
            (id,access_token,station_id,consent_at,status,created_at,updated_at,lead_arm,member_id,mode,coach_shared,leaderboard_shared)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''',
            (sid, token, body.station_id, now, 'created', now, now, body.lead_arm, member['id'] if member else None,
             body.mode, int(bool(member) and body.share_with_coach),
             int(bool(member) and body.mode == 'round' and body.enter_leaderboard)))
    if member is not None:
        return {'session_id': sid, 'status': 'created'}
    return {'session_id': sid, 'session_token': token, 'status': 'created'}


@app.get('/api/sessions/current')
def current_session(member=Depends(member_auth.require_member)):
    with connection() as con:
        row = con.execute('SELECT id FROM sessions WHERE member_id=? ORDER BY created_at DESC, id DESC LIMIT 1',
                          (member['id'],)).fetchone()
    return {'session_id': row['id'] if row else None}


@app.get('/api/sessions/history')
def review_history(member=Depends(member_auth.require_member)):
    with connection() as con:
        rows = con.execute('''SELECT id, created_at, status, mode, result_json FROM sessions
            WHERE member_id=? ORDER BY created_at DESC, id DESC LIMIT 100''', (member['id'],)).fetchall()
    return [{'session_id': row['id'], 'created_at': row['created_at'], 'status': row['status'], 'mode': row['mode'],
             'summary': {key: value for key, value in
                         (json.loads(row['result_json']).get('round_summary') or {}).items() if key != 'events'}
             if row['status'] == 'completed' and row['result_json'] else None}
            for row in rows]


@app.get('/api/sessions/leaderboard')
def leaderboard(member=Depends(member_auth.require_member)):
    with connection() as con:
        rows = con.execute('''SELECT sessions.member_id, result_json, profile_json
            FROM sessions JOIN members ON members.id=sessions.member_id
            WHERE station_id=? AND leaderboard_shared=1 AND status='completed' AND mode='round' ''', (STATION_ID,)).fetchall()
    scores = {}
    for row in rows:
        result = json.loads(row['result_json'] or '{}')
        summary = result.get('round_summary') or {}
        alias = json.loads(row['profile_json'] or '{}').get('ring_name')
        if not alias or summary.get('quality') != 'estimated' or result.get('duration_seconds', 0) < 170:
            continue
        entry = {'ring_name': alias, 'total': summary['total']}
        if entry['total'] > scores.get(row['member_id'], {'total': -1})['total']:
            scores[row['member_id']] = entry
    return sorted(scores.values(), key=lambda entry: (-entry['total'], entry['ring_name']))[:10]


@app.get('/api/sessions/coach')
def shared_reviews(coach=Depends(member_auth.require_coach)):
    with connection() as con:
        rows = con.execute('''SELECT sessions.id, created_at, status, mode, profile_json, first_name
            FROM sessions JOIN members ON members.id=sessions.member_id
            WHERE station_id=? AND coach_shared=1 AND video_path IS NOT NULL
            ORDER BY created_at DESC LIMIT 100''', (STATION_ID,)).fetchall()
    return [{'session_id': row['id'], 'created_at': row['created_at'], 'status': row['status'], 'mode': row['mode'],
             'member': json.loads(row['profile_json'] or '{}').get('ring_name') or row['first_name']} for row in rows]


def shared_review(session_id, member):
    if member_auth.is_coach(member):
        with connection() as con:
            row = con.execute('SELECT * FROM sessions WHERE id=? AND station_id=? AND coach_shared=1',
                              (session_id, STATION_ID)).fetchone()
        if row is not None:
            return dict(row)
    return find_session(session_id, '', member)


@app.get('/api/sessions/{session_id}/notes')
def review_notes(session_id: str, member=Depends(member_auth.require_member)):
    shared_review(session_id, member)
    with connection() as con:
        rows = con.execute('''SELECT time_seconds, note, flagged FROM review_notes
            WHERE session_id=? ORDER BY time_seconds, created_at''', (session_id,)).fetchall()
    return [dict(row) for row in rows]


@app.post('/api/sessions/{session_id}/notes', status_code=201)
def add_review_note(session_id: str, body: ReviewNote, coach=Depends(member_auth.require_coach)):
    text = body.note.strip()
    if not text:
        raise HTTPException(422, 'Enter a note.')
    with connection() as con:
        note = con.execute('''INSERT INTO review_notes (id, session_id, coach_id, time_seconds, note, flagged, created_at)
            SELECT ?, id, ?, ?, ?, ?, ? FROM sessions
            WHERE id=? AND station_id=? AND coach_shared=1 AND video_path IS NOT NULL RETURNING id''',
                           (str(uuid4()), coach['id'], body.time_seconds, text, int(body.flagged),
                            utcnow(), session_id, STATION_ID)).fetchone()
    if note is None:
        raise HTTPException(404, 'Shared clip is unavailable.')
    return {'id': note['id']}


@app.post('/api/sessions/{session_id}/stop-sharing', status_code=204)
def stop_sharing(session_id: str, member=Depends(member_auth.require_member)):
    find_session(session_id, '', member)
    with connection() as con:
        con.execute('UPDATE sessions SET coach_shared=0, leaderboard_shared=0 WHERE id=? AND member_id=?',
                    (session_id, member['id']))


@app.get('/api/sessions/{session_id}')
def session_status(session_id: str, credentials=Depends(session_credentials)):
    row = find_session(session_id, *credentials)
    import json
    return {
        'session_id': row['id'], 'status': row['status'],
        'created_at': row['created_at'],
        'mode': row['mode'],
        'video_available': bool(row['video_path']),
        'shared': bool(row['coach_shared'] or row['leaderboard_shared']),
        'result': json.loads(row['result_json']) if row['result_json'] else None,
    }


def video_format(head: bytes):
    if len(head) >= 12 and head[4:8] == b'ftyp':
        return '.mov' if head[8:12] == b'qt  ' else '.mp4'
    if head.startswith(b'\x1a\x45\xdf\xa3'):
        return '.webm'
    return None


@app.get('/api/sessions/{session_id}/video')
def play_video(session_id: str, member=Depends(member_auth.require_member)):
    row = shared_review(session_id, member)
    path = Path(row['video_path']) if row['video_path'] else None
    types = {'.mp4': 'video/mp4', '.mov': 'video/quicktime', '.webm': 'video/webm'}
    if path is None or path.suffix not in types or not path.is_file():
        raise HTTPException(404, 'The clip is no longer available.')
    return FileResponse(path, media_type=types[path.suffix], headers={'X-Content-Type-Options': 'nosniff'})


@app.post('/api/sessions/{session_id}/video', status_code=202)
async def upload_video(session_id: str, video: UploadFile, credentials=Depends(session_credentials)):
    row = find_session(session_id, *credentials)
    limit = MAX_ROUND_UPLOAD_BYTES if row['mode'] == 'round' else MAX_UPLOAD_BYTES
    formats = {'video/mp4': '.mp4', 'video/quicktime': '.mov', 'video/webm': '.webm'}
    if video.content_type not in formats:
        raise HTTPException(415, 'Only MP4, MOV or WebM is supported')
    tmp_path = UPLOAD_DIR / f'{session_id}.{secrets.token_hex(8)}.tmp'
    size = 0
    head = b''
    try:
        with tmp_path.open('wb') as out:
            while chunk := await video.read(1024 * 1024):
                if not head:
                    head = chunk[:16]
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, 'Video exceeds the size limit for this mode')
                out.write(chunk)
        suffix = video_format(head)
        if suffix != formats[video.content_type]:
            raise HTTPException(415, 'Invalid or mismatched video format')
        final_path = UPLOAD_DIR / (session_id + suffix)
        with connection() as con:
            con.execute('BEGIN IMMEDIATE')
            result = con.execute('UPDATE sessions SET status=?, video_path=?, video_bytes=?, updated_at=? WHERE id=? AND status=?',
                                 ('queued', str(final_path), size, utcnow(), session_id, 'created'))
            if result.rowcount != 1:
                raise HTTPException(409, 'Video already submitted')
            tmp_path.replace(final_path)
        return {'session_id': session_id, 'status': 'queued'}
    finally:
        await video.close()
        tmp_path.unlink(missing_ok=True)


@app.delete('/api/sessions/{session_id}')
def delete_session(session_id: str, credentials=Depends(session_credentials)):
    find_session(session_id, *credentials)
    with connection() as con:
        row = con.execute('DELETE FROM sessions WHERE id=? RETURNING video_path', (session_id,)).fetchone()
    if row and row['video_path']:
        Path(row['video_path']).unlink(missing_ok=True)
    return {'deleted': True}


MAX_ATTEMPTS = 3
LEASE_SECONDS = 300


def claim_job(worker_id: str, now: int | None = None):
    """Atomic lease claim with PostgreSQL SKIP LOCKED or SQLite serialization."""
    now = int(time.time()) if now is None else now
    eligibility = "((status='queued' AND next_attempt_at<=?) OR (status='processing' AND lease_until<=?)) AND attempt_count < ?"
    with connection() as con:
        if IS_POSTGRES:
            sql = f"""WITH available AS (
                SELECT id FROM sessions WHERE {eligibility}
                ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED
            ) UPDATE sessions AS s SET status='processing', worker_id=?,
                attempt_count=s.attempt_count+1, lease_until=?, updated_at=?
                FROM available WHERE s.id=available.id RETURNING s.*"""
            row = con.execute(sql, (now, now, MAX_ATTEMPTS, worker_id, now + LEASE_SECONDS, utcnow())).fetchone()
        else:
            con.execute('BEGIN IMMEDIATE')
            sql = f"""UPDATE sessions SET status='processing', worker_id=?,
                attempt_count=attempt_count+1, lease_until=?, updated_at=?
                WHERE id=(SELECT id FROM sessions WHERE {eligibility} ORDER BY created_at LIMIT 1)
                RETURNING *"""
            row = con.execute(sql, (worker_id, now + LEASE_SECONDS, utcnow(), now, now, MAX_ATTEMPTS)).fetchone()
    if row:
        JOBS_CLAIMED.inc()
    return dict(row) if row else None


def heartbeat(session_id: str, worker_id: str, stop: threading.Event):
    """Keep lease alive while the model is doing inference."""
    while not stop.wait(30):
        try:
            with connection() as con:
                row = con.execute("""UPDATE sessions SET lease_until=?
                    WHERE id=? AND worker_id=? AND status='processing'""",
                    (int(time.time()) + LEASE_SECONDS, session_id, worker_id))
                if row.rowcount != 1:
                    return
        except Exception:
            return


def finalize_job(session_id: str, worker_id: str, result: dict, error: str | None = None):
    """Only the current lease owner may finish, retry, or fail a job."""
    with connection() as con:
        con.execute('BEGIN IMMEDIATE')
        row = con.execute("SELECT attempt_count FROM sessions WHERE id=? AND worker_id=? AND status='processing'",
                          (session_id, worker_id)).fetchone()
        if not row:
            return None
        if error is None:
            state, delay = 'completed', 0
        elif row['attempt_count'] >= MAX_ATTEMPTS:
            state, delay = 'failed', 0
        else:
            state, delay = 'queued', min(60, 2 ** row['attempt_count'])
        con.execute("""UPDATE sessions SET status=?, result_json=?, worker_id=NULL,
            lease_until=0, next_attempt_at=?, updated_at=?
            WHERE id=? AND worker_id=? AND status='processing'""",
            (state, json.dumps(result), int(time.time()) + delay, utcnow(), session_id, worker_id))
    if state == 'completed':
        JOBS_SUCCEEDED.inc()
    elif state == 'queued':
        JOBS_RETRIED.inc()
    else:
        JOBS_FAILED.inc()
    return state


def analyze_claim(row):
    path = Path(row['video_path'])
    if not path.is_file():
        raise RuntimeError('Video missing from storage')
    result = {
        'analysis_type': 'ingestion_only',
        'video_bytes': row['video_bytes'],
        'technique_analyzed': False,
        'message': 'Video received and processed. Pose analysis requires a configured model asset.',
    }
    model_asset = os.environ.get('TOPTIGER_POSE_MODEL')
    if model_asset:
        from .pose_analysis import MAX_ROUND_SECONDS, analyze_video
        options = {'max_seconds': MAX_ROUND_SECONDS} if row.get('mode') == 'round' else {}
        result = analyze_video(path, Path(model_asset), row['lead_arm'], **options)
        result['video_bytes'] = row['video_bytes']
    else:
        try:
            p = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                                '-of', 'default=noprint_wrappers=1:nokey=1', str(path)],
                               capture_output=True, text=True, timeout=10)
            if p.returncode == 0:
                duration = float(p.stdout.strip())
                if 0 < duration <= 180:
                    result['duration_seconds'] = round(duration, 2)
        except (FileNotFoundError, ValueError, subprocess.TimeoutExpired):
            pass
    # Feedback is optional. The gateway sees only bounded structured observations,
    # never the uploaded video or a member's identity.
    gateway_url = os.environ.get('TOPTIGER_GATEWAY_URL')
    gateway_key = os.environ.get('TOPTIGER_GATEWAY_KEY')
    result['feedback_status'] = 'not_configured' if model_asset else 'pose_not_enabled'
    if gateway_url and gateway_key and result.get('analysis_type') == 'experimental_pose_extension_v1':
        try:
            import httpx
            payload = {
                'observations': {
                    'lead_arm': row['lead_arm'],
                    'extension_cycle_candidates': result.get('extension_cycle_candidates'),
                    'usable_frame_fraction': result['usable_frame_fraction'],
                    'duration_seconds': result['duration_seconds'],
                    'technique_analyzed': False,
                }
            }
            with httpx.Client(timeout=httpx.Timeout(50, connect=5), trust_env=False) as client:
                response = client.post(
                    gateway_url.rstrip('/') + '/v1/feedback',
                    headers={'Authorization': 'Bearer ' + gateway_key},
                    json=payload,
                )
                response.raise_for_status()
                data = response.json()
            feedback, backend = data['feedback'], data['backend']
            if not isinstance(feedback, str) or not feedback.strip() or backend not in ('mock', 'vllm'):
                raise ValueError('Invalid feedback response')
            result['experimental_feedback'] = feedback
            result['feedback_backend'] = backend
            result['feedback_status'] = 'generated_unreviewed'
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            result['feedback_status'] = 'unavailable'
    return result


def process_one():
    worker_id = secrets.token_hex(16)
    row = claim_job(worker_id)
    if row is None:
        return False
    stop = threading.Event()
    monitor = threading.Thread(target=heartbeat, args=(row['id'], worker_id, stop), daemon=True)
    monitor.start()
    start = time.monotonic()
    state = None
    try:
        result = analyze_claim(row)
        state = finalize_job(row['id'], worker_id, result)
    except Exception:
        # Avoid exposing filesystem paths or exception text to gym members.
        state = finalize_job(row['id'], worker_id,
                             {'message': 'Processing failed. Retry scheduled or limit reached.'}, 'processing error')
    finally:
        stop.set()
        monitor.join(timeout=1)
        PROCESSING_SECONDS.observe(time.monotonic() - start)
    if state in ('completed', 'failed'):
        try:
            review_push.notify_review(row.get('member_id'))
        except Exception:
            logging.getLogger(__name__).warning('Review push notification failed')
    return True
