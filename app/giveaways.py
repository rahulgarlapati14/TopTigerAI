"""Private, invitation-only event giveaways."""
import hashlib
import secrets
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .db import connection
from .member_auth import require_member

router = APIRouter(prefix='/api/auth/giveaways')


def init_giveaways(con):
    con.execute('''CREATE TABLE IF NOT EXISTS giveaway_campaigns (
        id TEXT PRIMARY KEY, title TEXT NOT NULL, prize TEXT NOT NULL, rules TEXT NOT NULL,
        opens_at BIGINT NOT NULL, closes_at BIGINT NOT NULL, closed_at BIGINT
    )''')
    con.execute('''CREATE TABLE IF NOT EXISTS giveaway_codes (
        code_hash TEXT PRIMARY KEY, campaign_id TEXT NOT NULL REFERENCES giveaway_campaigns(id) ON DELETE CASCADE,
        member_id TEXT REFERENCES members(id) ON DELETE SET NULL, redeemed_at BIGINT,
        UNIQUE (campaign_id, member_id)
    )''')


def code_hash(code):
    normalized = code.upper().replace('-', '').strip()
    return hashlib.sha256(normalized.encode()).hexdigest()


def create_campaign(con, campaign_id, title, prize, rules, opens_at, closes_at, count):
    con.execute('''INSERT INTO giveaway_campaigns (id,title,prize,rules,opens_at,closes_at)
        VALUES (?,?,?,?,?,?)''', (campaign_id, title, prize, rules, opens_at, closes_at))
    codes = []
    while len(codes) < count:
        raw = secrets.token_hex(8).upper()
        code = '-'.join(raw[start:start + 4] for start in range(0, len(raw), 4))
        inserted = con.execute('''INSERT INTO giveaway_codes (code_hash,campaign_id)
            VALUES (?,?) ON CONFLICT DO NOTHING''', (code_hash(code), campaign_id))
        if inserted.rowcount:
            codes.append(code)
    return codes


class Code(BaseModel):
    code: str = Field(min_length=12, max_length=24)


class Entry(Code):
    accept_rules: Literal[True]


def available_campaign(con, digest, now):
    return con.execute('''SELECT id,title,prize,rules,closes_at FROM giveaway_campaigns
        JOIN giveaway_codes ON campaign_id=id WHERE code_hash=? AND redeemed_at IS NULL
        AND opens_at<=? AND closes_at>? AND closed_at IS NULL''', (digest, now, now)).fetchone()


def my_entries(con, member_id):
    rows = con.execute('''SELECT id,title,prize,closes_at,redeemed_at FROM giveaway_codes
        JOIN giveaway_campaigns ON campaign_id=id WHERE member_id=? ORDER BY redeemed_at DESC''',
                       (member_id,)).fetchall()
    return [dict(row) for row in rows]


@router.get('')
def list_entries(member=Depends(require_member)):
    with connection() as con:
        return {'entries': my_entries(con, member['id'])}


@router.post('/preview')
def preview(body: Code, member=Depends(require_member)):
    with connection() as con:
        campaign = available_campaign(con, code_hash(body.code), int(time.time()))
        if campaign is None:
            raise HTTPException(404, 'This event code is unavailable. Check the code or ask at the event.')
        return dict(campaign)


@router.post('/redeem')
def redeem(body: Entry, member=Depends(require_member)):
    digest = code_hash(body.code)
    with connection() as con:
        # Serialize redemption and administrative close on the campaign row.
        con.execute('''UPDATE giveaway_campaigns SET id=id
            WHERE id=(SELECT campaign_id FROM giveaway_codes WHERE code_hash=?)''', (digest,))
        now = int(time.time())
        campaign = available_campaign(con, digest, now)
        existing = con.execute('''SELECT member_id,redeemed_at FROM giveaway_codes
            WHERE code_hash=?''', (digest,)).fetchone()
        if existing and existing['redeemed_at'] is not None and existing['member_id'] == member['id']:
            return {'entries': my_entries(con, member['id'])}
        if campaign is None:
            raise HTTPException(404, 'This event code is unavailable. Check the code or ask at the event.')
        already_entered = con.execute('SELECT 1 FROM giveaway_codes WHERE campaign_id=? AND member_id=?',
                                      (campaign['id'], member['id'])).fetchone()
        if already_entered:
            raise HTTPException(409, 'You already entered this giveaway.')
        con.execute('UPDATE giveaway_codes SET member_id=?,redeemed_at=? WHERE code_hash=?',
                    (member['id'], now, digest))
        return {'entries': my_entries(con, member['id'])}
