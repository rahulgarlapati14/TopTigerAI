"""Member credentials, browser sessions, and onboarding profiles."""
import base64
import binascii
import hashlib
import hmac
import json
import os
import re
import secrets
import smtplib
import ssl
import time
from datetime import datetime, timezone
from email.message import EmailMessage
from urllib.parse import urlsplit
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pathlib import Path
from pydantic import BaseModel, Field, SecretStr, field_validator

from .db import columns, connection

COOKIE = 'toptiger_member'
SESSION_SECONDS = 8 * 60 * 60
REQUEST_HEADER = 'X-TopTiger-Request'
EMAIL = re.compile(r'[^@\s]+@[^@\s]+\.[^@\s]+', re.ASCII)
TOKEN = re.compile(r'[A-Za-z0-9_-]{43}')
router = APIRouter(prefix='/api/auth')


def init_members(con):
    con.execute('''CREATE TABLE IF NOT EXISTS members (
        id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
        first_name TEXT NOT NULL, last_name TEXT NOT NULL, profile_json TEXT
    )''')
    if 'registered_at' not in columns(con, 'members'):
        con.execute('ALTER TABLE members ADD COLUMN registered_at TEXT')
    if 'email_verified_at' not in columns(con, 'members'):
        con.execute('ALTER TABLE members ADD COLUMN email_verified_at BIGINT')
    con.execute('''CREATE TABLE IF NOT EXISTS member_email_tokens (
        token_hash TEXT PRIMARY KEY, member_id TEXT NOT NULL REFERENCES members(id) ON DELETE CASCADE,
        purpose TEXT NOT NULL, expires_at BIGINT NOT NULL
    )''')
    con.execute('''CREATE TABLE IF NOT EXISTS member_sessions (
        token_hash TEXT PRIMARY KEY, member_id TEXT NOT NULL REFERENCES members(id) ON DELETE CASCADE,
        expires_at BIGINT NOT NULL
    )''')
    con.execute('CREATE INDEX IF NOT EXISTS member_sessions_expiry ON member_sessions(expires_at)')
    con.execute('''CREATE TABLE IF NOT EXISTS member_auth_limits (
        bucket TEXT PRIMARY KEY, expires_at BIGINT NOT NULL, attempts INTEGER NOT NULL
    )''')
    con.execute('CREATE INDEX IF NOT EXISTS member_auth_limits_expiry ON member_auth_limits(expires_at)')
    con.execute('''CREATE TABLE IF NOT EXISTS coaches (
        member_id TEXT PRIMARY KEY REFERENCES members(id) ON DELETE CASCADE
    )''')


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: SecretStr = Field(max_length=128)


class Signup(Credentials):
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)


class FighterProfile(BaseModel):
    ring_name: str = Field(max_length=20)
    tiger_type: Literal['', 'male', 'female']
    finish: Literal['amber', 'ivory', 'copper']
    experience: Literal['beginner', 'rookie', 'developing', 'skilled']
    training_months: int = Field(ge=0, le=1500)
    goals: list[Literal['basics', 'technique', 'fitness', 'weight', 'confidence', 'competition']] = Field(min_length=1, max_length=6)
    photo: str | None = Field(default=None, max_length=180000)

    @field_validator('photo')
    @classmethod
    def validate_photo(cls, value):
        if value is None:
            return None
        prefix = 'data:image/jpeg;base64,'
        if value.startswith(prefix):
            try:
                image = base64.b64decode(value[len(prefix):], validate=True)
                if image.startswith(b'\xff\xd8\xff') and image.endswith(b'\xff\xd9'):
                    return value
            except binascii.Error:
                pass
        raise ValueError('Choose a JPEG profile photo.')


class DeleteAccount(BaseModel):
    password: SecretStr = Field(max_length=128)


class RecoveryEmail(BaseModel):
    email: str = Field(max_length=254)


class EmailToken(BaseModel):
    token: SecretStr = Field(min_length=43, max_length=43)


class ResetPassword(EmailToken):
    password: SecretStr = Field(min_length=15, max_length=128)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def password_digest(password, salt):
    # OWASP scrypt work factor N=2^15, r=8, p=3.
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=3,
                          maxmem=64 * 1024 * 1024, dklen=32).hex()


def normalized_email(value):
    value = value.strip().lower()
    if not EMAIL.fullmatch(value) or not value.isascii():
        raise HTTPException(422, 'Enter a valid email address.')
    return value


def reserve_attempt(bucket, limit):
    now = int(time.time())
    expiry = now + 15 * 60
    with connection() as con:
        con.execute('DELETE FROM member_auth_limits WHERE expires_at <= ?', (now,))
        row = con.execute('''INSERT INTO member_auth_limits (bucket, expires_at, attempts)
            VALUES (?,?,1) ON CONFLICT(bucket) DO UPDATE SET attempts=member_auth_limits.attempts+1
            WHERE member_auth_limits.attempts < ? RETURNING attempts''',
                          (digest(bucket), expiry, limit)).fetchone()
    if row is None:
        raise HTTPException(429, 'Too many attempts. Try again in 15 minutes.',
                            headers={'Retry-After': '900'})


def source(request):
    if os.environ.get('TOPTIGER_PILOT_AUTH_KEY') or os.environ.get('TOPTIGER_PUBLIC_MVP') == '1':
        # The private API receives this header from Caddy, which overwrites client input.
        client = request.headers.get('X-TopTiger-Client')
        if client:
            return client
    return request.client.host if request.client else 'unknown'


def cookie_secure(request):
    return request.url.scheme == 'https' or request.url.hostname not in {'localhost', '127.0.0.1', '::1'}


def secure_transport(request, behind_pilot_proxy):
    return (not cookie_secure(request) or request.url.scheme == 'https'
            or (behind_pilot_proxy and request.headers.get('X-Forwarded-Proto') == 'https'))


def session_hash(request):
    token = request.cookies.get(COOKIE, '')
    return digest(token) if TOKEN.fullmatch(token) else None


def find_member(request: Request):
    token = session_hash(request)
    if token is None:
        return None
    with connection() as con:
        return con.execute('''SELECT members.id, email, first_name, last_name, profile_json, email_verified_at
            FROM member_sessions JOIN members ON members.id=member_sessions.member_id
            WHERE token_hash=? AND expires_at>?''', (token, int(time.time()))).fetchone()


def require_member(request: Request):
    member = find_member(request)
    if member is None:
        raise HTTPException(401, 'Sign in to continue.')
    return member


def member_data(member):
    with connection() as con:
        coach = con.execute('SELECT 1 FROM coaches WHERE member_id=?', (member['id'],)).fetchone()
    return {'email': member['email'], 'first_name': member['first_name'], 'last_name': member['last_name'],
            'profile': json.loads(member['profile_json']) if member['profile_json'] else None,
            'coach': coach is not None, 'email_verified': member['email_verified_at'] is not None}


def is_coach(member):
    with connection() as con:
        return con.execute('SELECT 1 FROM coaches WHERE member_id=?', (member['id'],)).fetchone() is not None


def require_coach(member=Depends(require_member)):
    if not is_coach(member):
        raise HTTPException(403, 'Coach access required.')
    return member


def issue_session(con, request, response, member_id):
    token, now = secrets.token_urlsafe(32), int(time.time())
    con.execute('DELETE FROM member_sessions WHERE expires_at <= ?', (now,))
    old_token = session_hash(request)
    if old_token is not None:
        con.execute('DELETE FROM member_sessions WHERE token_hash=?', (old_token,))
    con.execute('INSERT INTO member_sessions (token_hash, member_id, expires_at) VALUES (?,?,?)',
                (digest(token), member_id, now + SESSION_SECONDS))
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True,
                        secure=cookie_secure(request), samesite='strict')


def email_available():
    origin = urlsplit(os.getenv('TOPTIGER_PUBLIC_ORIGIN', ''))
    return (origin.scheme == 'https' and bool(origin.hostname) and not origin.username
            and origin.path in ('', '/') and not origin.query and not origin.fragment
            and all(os.getenv('TOPTIGER_SMTP_' + name) for name in ('HOST', 'USER', 'PASSWORD', 'FROM')))


def send_member_link(member_id, address, purpose):
    if not email_available():
        return
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    with connection() as con:
        # Serialize replacement of an earlier email link for the same account.
        con.execute('UPDATE members SET id=id WHERE id=?', (member_id,))
        con.execute('DELETE FROM member_email_tokens WHERE expires_at<=? OR (member_id=? AND purpose=?)',
                    (now, member_id, purpose))
        con.execute('INSERT INTO member_email_tokens VALUES (?,?,?,?)',
                    (digest(token), member_id, purpose, now + 1800))
    message = EmailMessage()
    message['From'] = os.environ['TOPTIGER_SMTP_FROM']
    message['To'] = address
    message['Subject'] = 'Reset your TopTigerAI password' if purpose == 'reset' else 'Verify your TopTigerAI email'
    link = os.environ['TOPTIGER_PUBLIC_ORIGIN'].rstrip('/') + '/#' + purpose + '=' + token
    message.set_content(f'{message["Subject"]}:\n\n{link}\n\nThis link expires in 30 minutes.')
    try:
        with smtplib.SMTP_SSL(os.environ['TOPTIGER_SMTP_HOST'], int(os.getenv('TOPTIGER_SMTP_PORT', '465')),
                              context=ssl.create_default_context(), timeout=10) as smtp:
            smtp.login(os.environ['TOPTIGER_SMTP_USER'], os.environ['TOPTIGER_SMTP_PASSWORD'])
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException, ValueError):
        import logging
        logging.getLogger('uvicorn.error').warning('member_email_delivery_failed purpose=%s', purpose)


def consume_email_token(con, token, purpose):
    value = token.get_secret_value()
    if not TOKEN.fullmatch(value):
        raise HTTPException(400, 'This link is invalid or expired.')
    row = con.execute('''DELETE FROM member_email_tokens
        WHERE token_hash=? AND purpose=? AND expires_at>? RETURNING member_id''',
                      (digest(value), purpose, int(time.time()))).fetchone()
    if row is None:
        raise HTTPException(400, 'This link is invalid or expired.')
    return row['member_id']


@router.post('/email/resend', status_code=204)
def resend_email(background: BackgroundTasks, member=Depends(require_member)):
    reserve_attempt('verify-email:' + member['id'], 3)
    if member['email_verified_at'] is None:
        background.add_task(send_member_link, member['id'], member['email'], 'verify')


@router.post('/email/verify', status_code=204)
def verify_email(body: EmailToken):
    with connection() as con:
        lock_email_token_owner(con, body.token, 'verify')
        member_id = consume_email_token(con, body.token, 'verify')
        con.execute('UPDATE members SET email_verified_at=? WHERE id=?', (int(time.time()), member_id))


@router.post('/password/request', status_code=204)
def request_password(body: RecoveryEmail, request: Request, background: BackgroundTasks):
    reserve_attempt('reset-source:' + source(request), 120)
    email = normalized_email(body.email)
    reserve_attempt('reset-email:' + email, 3)
    with connection() as con:
        member = con.execute('SELECT id,email FROM members WHERE email=?', (email,)).fetchone()
    if member:
        background.add_task(send_member_link, member['id'], member['email'], 'reset')


@router.post('/password/reset', status_code=204)
def reset_password(body: ResetPassword, request: Request, response: Response):
    reserve_attempt('reset-submit:' + source(request), 30)
    with connection() as con:
        lock_email_token_owner(con, body.token, 'reset')
        member_id = consume_email_token(con, body.token, 'reset')
        salt = secrets.token_bytes(16)
        encoded = salt.hex() + ':' + password_digest(body.password.get_secret_value(), salt)
        con.execute('UPDATE members SET password_hash=? WHERE id=?', (encoded, member_id))
        con.execute('DELETE FROM member_sessions WHERE member_id=?', (member_id,))
    response.delete_cookie(COOKIE, httponly=True, secure=cookie_secure(request), samesite='strict')


def lock_email_token_owner(con, token, purpose):
    con.execute('''UPDATE members SET id=id WHERE id=(
        SELECT member_id FROM member_email_tokens WHERE token_hash=? AND purpose=? AND expires_at>?
    )''', (digest(token.get_secret_value()), purpose, int(time.time())))


@router.post('/signup', status_code=201)
def signup(body: Signup, request: Request, response: Response, background: BackgroundTasks):
    reserve_attempt('signup:' + source(request), 120 if os.getenv('TOPTIGER_PUBLIC_MVP') == '1' else 15)
    email = normalized_email(body.email)
    first_name, last_name = body.first_name.strip(), body.last_name.strip()
    password = body.password.get_secret_value()
    if not first_name or not last_name:
        raise HTTPException(422, 'Enter your first and last name.')
    if len(password) < 15:
        raise HTTPException(422, 'Use at least 15 characters for your password.')
    salt = secrets.token_bytes(16)
    encoded = salt.hex() + ':' + password_digest(password, salt)
    with connection() as con:
        member = con.execute('''INSERT INTO members (id, email, password_hash, first_name, last_name, registered_at)
            VALUES (?,?,?,?,?,?) ON CONFLICT(email) DO NOTHING
            RETURNING id, email, first_name, last_name, profile_json, email_verified_at''',
                             (str(uuid4()), email, encoded, first_name, last_name,
                              datetime.now(timezone.utc).isoformat())).fetchone()
        if member is None:
            raise HTTPException(409, 'Couldn’t create an account with that email. Try signing in.')
        issue_session(con, request, response, member['id'])
    background.add_task(send_member_link, member['id'], email, 'verify')
    return member_data(member)


@router.post('/login')
def login(body: Credentials, request: Request, response: Response):
    reserve_attempt('login-source:' + source(request), 120)
    email = normalized_email(body.email)
    bucket = 'login-member:' + email
    reserve_attempt(bucket, 10)
    with connection() as con:
        member = con.execute('SELECT * FROM members WHERE email=?', (email,)).fetchone()
    salt, expected = member['password_hash'].split(':') if member else ('00' * 16, '00' * 32)
    computed = password_digest(body.password.get_secret_value(), bytes.fromhex(salt))
    if not hmac.compare_digest(computed, expected) or member is None:
        raise HTTPException(401, 'Email or password is incorrect.')
    with connection() as con:
        locked = con.execute('UPDATE members SET id=id WHERE id=? AND password_hash=? RETURNING id',
                             (member['id'], member['password_hash'])).fetchone()
        if locked is None:
            raise HTTPException(401, 'Email or password is incorrect.')
        issue_session(con, request, response, member['id'])
        con.execute('DELETE FROM member_auth_limits WHERE bucket=?', (digest(bucket),))
    return member_data(member)


@router.get('/me')
def me(member=Depends(require_member)):
    return member_data(member)


@router.put('/profile')
def save_profile(body: FighterProfile, member=Depends(require_member)):
    with connection() as con:
        values = body.model_dump(exclude_unset=True)
        previous = json.loads(member['profile_json'] or '{}')
        profile = dict(previous, **values)
        con.execute('UPDATE members SET profile_json=? WHERE id=?', (json.dumps(profile), member['id']))
    return profile


@router.post('/logout', status_code=204)
def logout(request: Request, response: Response):
    token = session_hash(request)
    if token is not None:
        with connection() as con:
            con.execute('DELETE FROM member_sessions WHERE token_hash=?', (token,))
    response.delete_cookie(COOKIE, httponly=True, secure=cookie_secure(request), samesite='strict')


@router.post('/delete-account', status_code=204)
def delete_account(body: DeleteAccount, request: Request, response: Response, member=Depends(require_member)):
    reserve_attempt('delete-account:' + member['id'], 10)
    with connection() as con:
        row = con.execute('SELECT password_hash FROM members WHERE id=?', (member['id'],)).fetchone()
    if row is None:
        raise HTTPException(401, 'Sign in to continue.')
    salt, expected = row['password_hash'].split(':')
    if not hmac.compare_digest(password_digest(body.password.get_secret_value(), bytes.fromhex(salt)), expected):
        raise HTTPException(403, 'Password is incorrect.')
    with connection() as con:
        con.execute('BEGIN IMMEDIATE')
        from .db import IS_POSTGRES
        if IS_POSTGRES:
            con.execute('SELECT id FROM members WHERE id=? FOR UPDATE', (member['id'],))
        clips = con.execute('DELETE FROM sessions WHERE member_id=? RETURNING video_path', (member['id'],)).fetchall()
        for clip in clips:
            if clip['video_path']:
                Path(clip['video_path']).unlink(missing_ok=True)
        con.execute('DELETE FROM members WHERE id=?', (member['id'],))
    response.delete_cookie(COOKIE, httponly=True, secure=cookie_secure(request), samesite='strict')
