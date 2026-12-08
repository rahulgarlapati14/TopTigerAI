"""Opt-in gym presence and a coach-only registration roster."""
import json
import time
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .db import columns, connection
from .member_auth import require_coach, require_member

router = APIRouter(prefix='/api/auth/gym')
VISIT_SECONDS = 2 * 60 * 60
PAGE_SIZE = 25


def init_gym(con):
    con.execute('''CREATE TABLE IF NOT EXISTS gym_visits (
        member_id TEXT PRIMARY KEY REFERENCES members(id) ON DELETE CASCADE,
        tiger_id TEXT UNIQUE NOT NULL, level INTEGER NOT NULL, expires_at BIGINT NOT NULL
    )''')
    con.execute('CREATE INDEX IF NOT EXISTS gym_visits_expiry ON gym_visits(expires_at)')
    con.execute('''CREATE TABLE IF NOT EXISTS training_rounds (
        member_id TEXT NOT NULL REFERENCES members(id) ON DELETE CASCADE,
        round_id TEXT NOT NULL, completed_at BIGINT NOT NULL, PRIMARY KEY (member_id,round_id)
    )''')
    if 'quest' not in columns(con, 'training_rounds'):
        con.execute("ALTER TABLE training_rounds ADD COLUMN quest TEXT NOT NULL DEFAULT 'shadowboxing'")
    con.execute('''CREATE TABLE IF NOT EXISTS gym_bouts (
        id TEXT PRIMARY KEY, member_id TEXT NOT NULL REFERENCES members(id) ON DELETE CASCADE,
        outcome TEXT NOT NULL
    )''')
    con.execute('CREATE INDEX IF NOT EXISTS gym_bouts_member ON gym_bouts(member_id)')
    con.execute('''CREATE TABLE IF NOT EXISTS gym_invites (
        id TEXT UNIQUE NOT NULL,
        sender TEXT REFERENCES members(id) ON DELETE CASCADE,
        recipient TEXT REFERENCES members(id) ON DELETE CASCADE,
        status TEXT NOT NULL, expires_at BIGINT NOT NULL, PRIMARY KEY (sender,recipient)
    )''')


class CheckIn(BaseModel):
    level: int = Field(ge=1, le=10000)


def training_progress(con, member_id):
    total = con.execute('SELECT COUNT(*) AS total FROM training_rounds WHERE member_id=?', (member_id,)).fetchone()
    recent = con.execute('SELECT completed_at,quest FROM training_rounds WHERE member_id=? AND completed_at>=?',
                         (member_id, int(time.time()) - 7 * 86400)).fetchall()
    return {'rounds': total['total'], 'recent': [dict(row) for row in recent]}


@router.get('/progress')
def progress(member=Depends(require_member)):
    with connection() as con:
        return training_progress(con, member['id'])


@router.put('/progress/rounds/{round_id}')
def save_round(round_id: UUID, quest: Literal['shadowboxing', 'level'] = 'shadowboxing', member=Depends(require_member)):
    with connection() as con:
        con.execute('INSERT INTO training_rounds (member_id,round_id,completed_at,quest) VALUES (?,?,?,?) ON CONFLICT DO NOTHING',
                    (member['id'], str(round_id), int(time.time()), quest))
        return training_progress(con, member['id'])


@router.put('/presence', status_code=204)
def check_in(body: CheckIn, member=Depends(require_member)):
    if not member['profile_json']:
        raise HTTPException(409, 'Finish setting up your tiger before checking in.')
    now = int(time.time())
    with connection() as con:
        con.execute('DELETE FROM gym_visits WHERE expires_at<=?', (now,))
        con.execute('''INSERT INTO gym_visits (member_id,tiger_id,level,expires_at)
            VALUES (?,?,?,?) ON CONFLICT(member_id) DO UPDATE SET level=excluded.level''',
                    (member['id'], str(uuid4()), body.level, now + VISIT_SECONDS))


@router.delete('/presence', status_code=204)
def check_out(member=Depends(require_member)):
    with connection() as con:
        con.execute('DELETE FROM gym_visits WHERE member_id=?', (member['id'],))


@router.get('/presence')
def gym_presence(member=Depends(require_member)):
    with connection() as con:
        rows = con.execute('''SELECT tiger_id, member_id, level, profile_json
            FROM gym_visits JOIN members ON members.id=gym_visits.member_id
            WHERE expires_at>? ORDER BY tiger_id''', (int(time.time()),)).fetchall()
    tigers = []
    for row in rows:
        profile = json.loads(row['profile_json'] or '{}')
        tigers.append({
            'id': row['tiger_id'], 'name': profile.get('ring_name') or 'Tiger ' + row['tiger_id'][:4].upper(),
            'level': row['level'], 'finish': profile.get('finish', 'amber'),
            'experience': profile.get('experience'), 'you': row['member_id'] == member['id'],
        })
    return {'tigers': tigers}


def active_tiger(con, tiger_id, now):
    row = con.execute('SELECT member_id FROM gym_visits WHERE tiger_id=? AND expires_at>?',
                      (tiger_id, now)).fetchone()
    if row is None:
        raise HTTPException(404, 'This tiger has left the floor.')
    return row['member_id']


@router.get('/tigers/{tiger_id}')
def tiger_stats(tiger_id: str, member=Depends(require_member)):
    now = int(time.time())
    with connection() as con:
        target = active_tiger(con, tiger_id, now)
        records = con.execute('SELECT outcome,COUNT(*) AS total FROM gym_bouts WHERE member_id=? GROUP BY outcome',
                              (target,)).fetchall()
    record = {key: 0 for key in ('win', 'loss', 'draw')}
    record.update({row['outcome']: row['total'] for row in records})
    return {'record': record, 'bouts': sum(record.values())}


class BoutResult(BaseModel):
    outcome: Literal['win', 'loss', 'draw']


@router.post('/tigers/{tiger_id}/bouts', status_code=204)
def record_bout(tiger_id: str, body: BoutResult, coach=Depends(require_coach)):
    with connection() as con:
        target = active_tiger(con, tiger_id, int(time.time()))
        con.execute('INSERT INTO gym_bouts (id,member_id,outcome) VALUES (?,?,?)',
                    (str(uuid4()), target, body.outcome))


@router.post('/tigers/{tiger_id}/invite', status_code=204)
def invite_tiger(tiger_id: str, member=Depends(require_member)):
    now = int(time.time())
    with connection() as con:
        target = active_tiger(con, tiger_id, now)
        sender = con.execute('SELECT expires_at FROM gym_visits WHERE member_id=? AND expires_at>?',
                             (member['id'], now)).fetchone()
        if sender is None or target == member['id']:
            raise HTTPException(409, 'Check in before inviting another tiger.')
        con.execute("DELETE FROM gym_invites WHERE expires_at<=?", (now,))
        result = con.execute('''INSERT INTO gym_invites (id,sender,recipient,status,expires_at)
            VALUES (?,?,?,'pending',?) ON CONFLICT(sender,recipient) DO UPDATE
            SET id=excluded.id,status=excluded.status,expires_at=excluded.expires_at
            WHERE gym_invites.status IN ('cancelled','declined')''',
                             (str(uuid4()), member['id'], target, sender['expires_at']))
        if not result.rowcount:
            raise HTTPException(409, 'You already have an active challenge with this tiger.')


@router.get('/invites')
def gym_invites(member=Depends(require_member)):
    with connection() as con:
        rows = con.execute('''SELECT gym_invites.id,status,profile_json,recipient
            FROM gym_invites JOIN members ON members.id=CASE WHEN recipient=? THEN sender ELSE recipient END
            WHERE (recipient=? OR sender=?) AND status<>'declined' AND expires_at>?
            ORDER BY expires_at DESC''',
                           (member['id'], member['id'], member['id'], int(time.time()))).fetchall()
    return [{'id': row['id'], 'status': row['status'], 'incoming': row['recipient'] == member['id'],
             'name': json.loads(row['profile_json'] or '{}').get('ring_name') or 'Gym tiger'} for row in rows]


class InviteReply(BaseModel):
    status: Literal['accepted', 'declined', 'cancelled']


@router.put('/invites/{invite_id}', status_code=204)
def reply_to_invite(invite_id: str, body: InviteReply, member=Depends(require_member)):
    now = int(time.time())
    with connection() as con:
        if body.status == 'cancelled':
            result = con.execute("""UPDATE gym_invites SET status='cancelled'
                WHERE id=? AND (sender=? OR recipient=?) AND status IN ('pending','accepted') AND expires_at>?""",
                                 (invite_id, member['id'], member['id'], now))
        elif body.status == 'declined':
            result = con.execute("""DELETE FROM gym_invites
                WHERE id=? AND recipient=? AND status='pending' AND expires_at>?""",
                                 (invite_id, member['id'], now))
        else:
            result = con.execute('''UPDATE gym_invites SET status='accepted'
                WHERE id=? AND recipient=? AND status='pending' AND expires_at>?
                AND sender IN (SELECT member_id FROM gym_visits WHERE expires_at>?)
                AND recipient IN (SELECT member_id FROM gym_visits WHERE expires_at>?)''',
                                 (invite_id, member['id'], now, now, now))
        if not result.rowcount:
            raise HTTPException(409, 'This invite is no longer available.')


@router.get('/registrations')
def registrations(page: int = Query(1, ge=1, le=100000), coach=Depends(require_coach)):
    now = int(time.time())
    with connection() as con:
        summary = con.execute('''SELECT COUNT(*) AS total, COUNT(profile_json) AS ready,
            COUNT(gym_visits.member_id) AS present FROM members
            LEFT JOIN gym_visits ON gym_visits.member_id=members.id AND expires_at>?''', (now,)).fetchone()
        rows = con.execute('''SELECT first_name,last_name,email,profile_json,registered_at,
            gym_visits.level FROM members LEFT JOIN gym_visits
            ON gym_visits.member_id=members.id AND expires_at>?
            ORDER BY CASE WHEN registered_at IS NULL THEN 1 ELSE 0 END, registered_at DESC, members.id
            LIMIT ? OFFSET ?''', (now, PAGE_SIZE, (page - 1) * PAGE_SIZE)).fetchall()
    return {
        **dict(summary), 'page_size': PAGE_SIZE,
        'members': [{
            'name': row['first_name'] + ' ' + row['last_name'], 'email': row['email'],
            'ring_name': json.loads(row['profile_json'] or '{}').get('ring_name'),
            'registered_at': row['registered_at'], 'setup_complete': row['profile_json'] is not None,
            'level': row['level'],
        } for row in rows],
    }
