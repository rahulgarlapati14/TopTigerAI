"""Opt-in Web Push for completed reviews. Notifications never contain review data."""
import json
import logging
import os
import re
import time
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .db import connection
from .member_auth import require_member, session_hash

router = APIRouter(prefix='/api/auth/push')
logger = logging.getLogger(__name__)


class PushKeys(BaseModel):
    auth: str = Field(pattern=r'^[A-Za-z0-9_-]{22}={0,2}$')
    p256dh: str = Field(pattern=r'^[A-Za-z0-9_-]{87}=?$')


class Subscription(BaseModel):
    endpoint: str = Field(max_length=2048)
    keys: PushKeys


def supported_endpoint(endpoint):
    try:
        url = urlsplit(endpoint)
    except ValueError:
        return False
    host = url.hostname or ''
    provider = (
        (host == 'fcm.googleapis.com' and url.path.startswith('/fcm/send/'))
        or (host == 'updates.push.services.mozilla.com' and url.path.startswith(('/wpush/', '/push/')))
        or (re.fullmatch(r'[a-z0-9-]+\.push\.apple\.com', host) and url.path.startswith('/'))
    )
    return (url.scheme == 'https' and url.netloc == host and not url.query and not url.fragment
            and endpoint.isascii() and not any(char.isspace() for char in endpoint) and bool(provider))


def init_push(con):
    con.execute('''CREATE TABLE IF NOT EXISTS review_push_subscriptions (
        token_hash TEXT PRIMARY KEY REFERENCES member_sessions(token_hash) ON DELETE CASCADE,
        endpoint TEXT UNIQUE NOT NULL, subscription_json TEXT NOT NULL
    )''')


@router.get('')
def push_settings(request: Request, member=Depends(require_member)):
    public_key = os.environ.get('TOPTIGER_PUSH_PUBLIC_KEY')
    with connection() as con:
        row = con.execute('SELECT 1 FROM review_push_subscriptions WHERE token_hash=?',
                          (session_hash(request),)).fetchone()
    return {'public_key': public_key, 'enabled': row is not None}


@router.put('', status_code=204)
def enable_push(body: Subscription, request: Request, member=Depends(require_member)):
    if not os.environ.get('TOPTIGER_PUSH_PUBLIC_KEY'):
        raise HTTPException(503, 'Push notifications are not configured.')
    if not supported_endpoint(body.endpoint):
        raise HTTPException(422, 'This browser’s push service is unsupported.')
    token = session_hash(request)
    with connection() as con:
        con.execute('DELETE FROM review_push_subscriptions WHERE endpoint=? AND token_hash<>?', (body.endpoint, token))
        con.execute('''INSERT INTO review_push_subscriptions (token_hash, endpoint, subscription_json)
            VALUES (?,?,?) ON CONFLICT(token_hash) DO UPDATE SET endpoint=excluded.endpoint,
            subscription_json=excluded.subscription_json''', (token, body.endpoint, body.model_dump_json()))


@router.delete('', status_code=204)
def disable_push(request: Request, member=Depends(require_member)):
    with connection() as con:
        con.execute('DELETE FROM review_push_subscriptions WHERE token_hash=?', (session_hash(request),))


def notify_review(member_id):
    private_key = os.environ.get('TOPTIGER_PUSH_PRIVATE_KEY')
    subject = os.environ.get('TOPTIGER_PUSH_SUBJECT')
    if not member_id or not private_key or not subject:
        return
    import requests
    from pywebpush import webpush, WebPushException

    class NoRedirects(requests.Session):
        def request(self, method, url, **kwargs):
            return super().request(method, url, **{**kwargs, 'allow_redirects': False})

    with connection() as con:
        rows = con.execute('''SELECT endpoint, subscription_json FROM review_push_subscriptions p
            JOIN member_sessions s ON s.token_hash=p.token_hash WHERE member_id=? AND expires_at>?
            ORDER BY expires_at DESC LIMIT 3''', (member_id, int(time.time()))).fetchall()
    with NoRedirects() as sender:
        sender.trust_env = False
        for row in rows:
            if not supported_endpoint(row['endpoint']):
                continue
            try:
                webpush(json.loads(row['subscription_json']), 'Your boxing video review has finished.',
                        vapid_private_key=private_key, vapid_claims={'sub': subject}, timeout=5, ttl=3600,
                        requests_session=sender)
            except WebPushException as exc:
                if exc.response is not None and exc.response.status_code in (404, 410):
                    with connection() as con:
                        con.execute('DELETE FROM review_push_subscriptions WHERE endpoint=?', (row['endpoint'],))
            except (requests.RequestException, ValueError):
                logger.info('Review push delivery unavailable')
