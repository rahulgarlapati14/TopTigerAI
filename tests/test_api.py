import os
import tempfile
from pathlib import Path
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import httpx
import pytest

_TEST_DIR = tempfile.TemporaryDirectory()
os.environ['TOPTIGER_DATA_DIR'] = _TEST_DIR.name

from fastapi.testclient import TestClient
from app.main import app, process_one
from app import main, pose_analysis
from app import worker
from app.db import connection

client = TestClient(app)


@pytest.fixture(autouse=True)
def legacy_station_mode(monkeypatch):
    monkeypatch.setenv('TOPTIGER_ALLOW_LEGACY_SESSIONS', '1')


def test_member_auth_profile_and_video_ownership(monkeypatch):
    monkeypatch.delenv('TOPTIGER_ALLOW_LEGACY_SESSIONS')
    headers = {'X-TopTiger-Request': '1'}
    password = 'a long sample password'
    create = {'station_id': 'demo-station', 'consent': True}
    with TestClient(app, base_url='https://localhost') as alice, TestClient(app, base_url='https://localhost') as bob:
        assert bob.post('/api/sessions', json=create).status_code == 401
        for browser, name in ((alice, 'alice'), (bob, 'bob')):
            details = {'email': name + '@example.com', 'password': password, 'first_name': name, 'last_name': 'Boxer'}
            assert browser.post('/api/auth/signup', json=details).status_code == 403
            result = browser.post('/api/auth/signup', json=details, headers=headers)
            assert result.status_code == 201, result.text
            assert result.json()['profile'] is None
            assert all(flag in result.headers['set-cookie'].lower()
                       for flag in ('secure', 'httponly', 'samesite=strict'))
        with connection() as db:
            stored = db.execute('SELECT password_hash FROM members WHERE email=?', ('alice@example.com',)).fetchone()
            assert password not in stored['password_hash']
            cookie = alice.cookies.get('toptiger_member')
            assert db.execute('SELECT 1 FROM member_sessions WHERE token_hash=?', (cookie,)).fetchone() is None

        profile = {'ring_name': 'Southpaw', 'tiger_type': '', 'finish': 'amber',
                   'experience': 'rookie', 'training_months': 3, 'goals': ['basics']}
        assert alice.put('/api/auth/profile', json=profile, headers=headers).json() == profile
        assert alice.post('/api/sessions', json=create).status_code == 403
        created = alice.post('/api/sessions', json=create, headers=headers)
        assert created.status_code == 201
        assert 'session_token' not in created.json()
        sid = created.json()['session_id']
        path = '/api/sessions/' + sid
        assert alice.get('/api/sessions/current').json() == {'session_id': sid}
        assert bob.get('/api/sessions/current').json() == {'session_id': None}
        assert bob.get(path).status_code == 404
        assert bob.delete(path, headers=headers).status_code == 404
        video = {'video': ('clip.mp4', b'\x00\x00\x00\x18ftypisom' + b'0' * 32, 'video/mp4')}
        assert bob.post(path + '/video', headers=headers, files=video).status_code == 404
        assert alice.post(path + '/video', headers=headers, files=video).status_code == 202
        assert alice.get(path).json()['status'] == 'queued'
        assert alice.post('/api/auth/logout', headers=headers).status_code == 204
        assert alice.get('/api/auth/me').status_code == 401
        assert alice.get('/api/auth/me', headers={'Cookie': 'toptiger_member=' + cookie}).status_code == 401
        assert alice.get(path).status_code == 401
        login = {'email': 'ALICE@example.com', 'password': password}
        assert alice.post('/api/auth/login', headers=headers, json={**login, 'password': 'wrong'}).status_code == 401
        restored = alice.post('/api/auth/login', headers=headers, json=login)
        assert restored.json()['profile'] == profile, restored.text
        assert alice.delete(path, headers=headers).status_code == 200


def start():
    res = client.post('/api/sessions', json={'station_id':'demo-station','consent':True})
    assert res.status_code == 201
    return res.json()


def auth(session):
    return {'X-Session-Token': session['session_token']}


def test_shared_round_permissions_history_and_data_deletion(monkeypatch):
    monkeypatch.delenv('TOPTIGER_ALLOW_LEGACY_SESSIONS')
    headers = {'X-TopTiger-Request': '1'}
    password = 'a long sample password'
    with TestClient(app, base_url='https://localhost') as member, TestClient(app, base_url='https://localhost') as coach:
        for browser, name in [(member, 'round-owner'), (coach, 'round-coach')]:
            body = {'email': name + '@example.com', 'password': password, 'first_name': name, 'last_name': 'Boxer'}
            assert browser.post('/api/auth/signup', json=body, headers=headers).status_code == 201
        profile = {'ring_name': 'Test tiger', 'tiger_type': '', 'finish': 'amber',
                   'experience': 'rookie', 'training_months': 4, 'goals': ['basics']}
        assert member.put('/api/auth/profile', json=profile, headers=headers).status_code == 200
        program = '/api/auth/gym/program'
        assert member.get(program).json() == {'current': None, 'last_completed': None}
        assert member.put(program + '/sessions/2', headers=headers).status_code == 409
        first = member.put(program + '/sessions/1', headers=headers).json()['current']
        assert first['track'] == 'rookie' and first['lesson'] == 1
        assert member.get(program).json()['current'] == first
        assert coach.get(program).json()['current'] is None
        done = member.put(program + '/sessions/1/complete', headers=headers, json={'difficulty': 'hard'})
        assert done.json()['last_completed']['feedback'] == 'hard'
        second = member.put(program + '/sessions/2', headers=headers).json()['current']
        assert second['lesson'] == 1 and second['adjustment'] == 'shorter'
        assert member.put(program + '/sessions/2/complete', headers=headers, json={'difficulty': 'easy'}).status_code == 200
        third = member.put(program + '/sessions/3', headers=headers).json()['current']
        assert third['lesson'] == 2 and third['adjustment'] == 'challenge'
        assert coach.get('/api/sessions/coach').status_code == 403
        with connection() as db:
            db.execute("INSERT INTO coaches (member_id) SELECT id FROM members WHERE email='round-coach@example.com'")
        options = {'station_id': 'demo-station', 'consent': True, 'mode': 'round',
                   'share_with_coach': True, 'enter_leaderboard': True}
        created = member.post('/api/sessions', json=options, headers=headers)
        assert created.status_code == 201
        sid = created.json()['session_id']
        path = '/api/sessions/' + sid
        assert coach.get('/api/sessions/coach').json() == []
        video = {'video': ('clip.mp4', b'\x00\x00\x00\x18ftypisom' + b'0' * 32, 'video/mp4')}
        assert member.post(path + '/video', headers=headers, files=video).status_code == 202
        assert coach.get(path + '/video', headers={'Range': 'bytes=0-5'}).status_code == 206
        assert coach.get(path).status_code == 404
        note = {'time_seconds': 2, 'note': 'Coach feedback', 'flagged': True}
        assert member.post(path + '/notes', json=note, headers=headers).status_code == 403
        assert coach.post(path + '/notes', json=note, headers=headers).status_code == 201
        assert member.get(path + '/notes').json()[0]['note'] == 'Coach feedback'
        with connection() as db:
            import json
            result = {'duration_seconds': 180, 'round_summary': {'quality': 'estimated', 'total': 20, 'events': []}}
            db.execute("UPDATE sessions SET status='completed', result_json=? WHERE id=?", (json.dumps(result), sid))
        history = member.get('/api/sessions/history').json()
        assert history[0]['summary']['total'] == 20
        assert 'events' not in history[0]['summary']
        assert coach.get('/api/sessions/leaderboard').json() == [{'ring_name': 'Test tiger', 'total': 20}]
        assert member.post(path + '/stop-sharing', headers=headers).status_code == 204
        assert coach.get(path + '/video').status_code == 404
        assert coach.get('/api/sessions/leaderboard').json() == []
        assert member.post('/api/auth/delete-account', json={'password': password}, headers=headers).status_code == 204
        assert member.get('/api/auth/me').status_code == 401
        with connection() as db:
            assert db.execute('SELECT id FROM sessions WHERE id=?', (sid,)).fetchone() is None
            assert db.execute('SELECT id FROM review_notes WHERE session_id=?', (sid,)).fetchone() is None


def test_push_opt_in_is_session_bound_and_rejects_unsupported_endpoints(monkeypatch):
    monkeypatch.setenv('TOPTIGER_PUSH_PUBLIC_KEY', 'sample-test-key')
    headers = {'X-TopTiger-Request': '1'}
    body = {'email': 'push-member@example.com', 'password': 'a long sample password',
            'first_name': 'Test', 'last_name': 'Boxer'}
    with TestClient(app, base_url='https://localhost') as member:
        assert member.get('/api/auth/push').status_code == 401
        assert member.post('/api/auth/signup', json=body, headers=headers).status_code == 201
        subscription = {'endpoint': 'https://localhost/fcm/send/test',
                        'keys': {'auth': 'A' * 22, 'p256dh': 'B' * 87}}
        assert member.put('/api/auth/push', json=subscription, headers=headers).status_code == 422
        subscription['endpoint'] = 'https://fcm.googleapis.com/fcm/send/test'
        assert member.put('/api/auth/push', json=subscription, headers=headers).status_code == 204
        assert member.get('/api/auth/push').json()['enabled'] is True
        assert member.post('/api/auth/logout', headers=headers).status_code == 204
        with connection() as db:
            assert db.execute('SELECT 1 FROM review_push_subscriptions WHERE endpoint=?',
                              (subscription['endpoint'],)).fetchone() is None


def test_consent_required():
    assert client.post('/api/sessions', json={'station_id':'demo-station','consent':False}).status_code == 422


def test_cloud_browser_session_requires_signed_unexpired_cookie(monkeypatch):
    monkeypatch.setattr(main, 'PILOT_AUTH_KEY', 'test-pilot-secret')
    with TestClient(app, base_url='https://localhost') as browser:
        assert browser.get('/').status_code == 401
        create = {'station_id': 'demo-station', 'consent': True}
        assert browser.post('/api/sessions', json=create).status_code == 401
        landing = browser.get('/', headers={'X-TopTiger-Pilot': 'verified'})
        assert landing.status_code == 200
        assert all(flag in landing.headers['set-cookie'].lower()
                   for flag in ('secure', 'httponly', 'samesite=strict'))
        assert browser.post('/api/sessions', json=create).status_code == 201
        claim = '1000.test-nonce'
        browser.cookies.set(main.PILOT_COOKIE, f'{claim}.{main.pilot_signature(claim)}', domain='localhost.local')
        assert browser.post('/api/sessions', json=create).status_code == 401


def test_unknown_station_rejected():
    assert client.post('/api/sessions', json={'station_id':'unknown','consent':True}).status_code == 404


def test_access_token_required():
    session = start()
    assert client.get('/api/sessions/'+session['session_id']).status_code == 401
    assert client.get('/api/sessions/'+session['session_id'],headers={'X-Session-Token':'incorrect'}).status_code == 404


def test_upload_queue_process_delete():
    session = start()
    path = '/api/sessions/'+session['session_id']
    video = b'\x00\x00\x00\x18ftypisom'+b'0'*32
    response = client.post(path+'/video',headers=auth(session),files={'video':('clip.mp4',video,'video/mp4')})
    assert response.status_code == 202, response.text
    assert response.json()['status'] == 'queued'
    assert client.post(path+'/video',headers=auth(session),files={'video':('clip.mp4',video,'video/mp4')}).status_code == 409
    assert process_one() is True
    status = client.get(path,headers=auth(session)).json()
    assert status['status']=='completed'
    assert status['result']['technique_analyzed'] is False
    assert client.delete(path,headers=auth(session)).status_code == 200
    assert client.get(path,headers=auth(session)).status_code == 404


@pytest.mark.parametrize('gateway_ok', [True, False])
def test_pose_results_survive_gateway_failure(monkeypatch, gateway_ok):
    monkeypatch.setenv('TOPTIGER_POSE_MODEL', 'worker-model.task')
    monkeypatch.setenv('TOPTIGER_GATEWAY_URL', 'http://inference-gateway:8001')
    monkeypatch.setenv('TOPTIGER_GATEWAY_KEY', 'test-key')
    analyze = MagicMock(return_value={
        'analysis_type': 'experimental_pose_extension_v1',
        'technique_analyzed': False,
        'extension_cycle_candidates': 0,
        'usable_frame_fraction': 1,
        'duration_seconds': 2,
    })
    monkeypatch.setattr(pose_analysis, 'analyze_video', analyze)
    post = MagicMock(return_value=httpx.Response(
        200 if gateway_ok else 503,
        request=httpx.Request('POST', 'http://inference-gateway:8001/v1/feedback'),
        json={'feedback': 'Use even lighting.', 'backend': 'vllm'},
    ))
    http = MagicMock()
    http.return_value.__enter__.return_value.post = post
    monkeypatch.setattr(httpx, 'Client', http)

    session = start()
    path = '/api/sessions/' + session['session_id']
    video = b'\x00\x00\x00\x18ftypisom' + b'0' * 32
    assert client.post(path + '/video', headers=auth(session),
                       files={'video': ('clip.mp4', video, 'video/mp4')}).status_code == 202
    assert process_one()

    status = client.get(path, headers=auth(session)).json()
    assert status['status'] == 'completed'
    assert status['result']['extension_cycle_candidates'] == 0
    assert post.call_args.kwargs['json'] == {'observations': {
        'lead_arm': 'left',
        'extension_cycle_candidates': 0,
        'usable_frame_fraction': 1,
        'duration_seconds': 2,
        'technique_analyzed': False,
    }}
    if gateway_ok:
        assert status['result']['feedback_status'] == 'generated_unreviewed'
        assert status['result']['experimental_feedback'] == 'Use even lighting.'
    else:
        assert status['result']['feedback_status'] == 'unavailable'
        assert 'experimental_feedback' not in status['result']
    video_path = analyze.call_args.args[0]
    assert client.delete(path, headers=auth(session)).status_code == 200
    assert not video_path.exists()


def test_invalid_format_rejected_and_retry_allowed():
    session = start()
    path='/api/sessions/'+session['session_id']+'/video'
    result=client.post(path,headers=auth(session),files={'video':('fake.mp4',b'not a video','video/mp4')})
    assert result.status_code == 415
    assert client.get('/api/sessions/'+session['session_id'],headers=auth(session)).json()['status']=='created'


def test_quicktime_upload_requires_matching_media_type():
    session = start()
    path = '/api/sessions/' + session['session_id']
    clip = b'\x00\x00\x00\x18ftypqt  ' + b'0' * 32
    assert client.post(path + '/video', headers=auth(session),
                       files={'video': ('clip.mp4', clip, 'video/mp4')}).status_code == 415
    assert client.post(path + '/video', headers=auth(session),
                       files={'video': ('clip.mov', clip, 'video/quicktime')}).status_code == 202
    assert process_one()
    assert client.get(path, headers=auth(session)).json()['status'] == 'completed'
    assert client.delete(path, headers=auth(session)).status_code == 200


def test_pilot_retention_expires_old_sessions_and_files(monkeypatch, tmp_path):
    expired, current = start(), start()
    old = datetime.now(timezone.utc) - timedelta(hours=25)
    with connection() as db:
        db.execute('UPDATE sessions SET updated_at=? WHERE id=?',
                   (old.isoformat(), expired['session_id']))
    orphan = tmp_path / 'old-upload.tmp'
    recent = tmp_path / 'recent-upload.mp4'
    orphan.touch()
    recent.touch()
    os.utime(orphan, (old.timestamp(), old.timestamp()))
    monkeypatch.setattr(worker, 'UPLOAD_DIR', tmp_path)

    worker.expire_pilot_data(24)

    assert client.get('/api/sessions/' + expired['session_id'], headers=auth(expired)).status_code == 404
    assert client.get('/api/sessions/' + current['session_id'], headers=auth(current)).status_code == 200
    assert not orphan.exists()
    assert recent.exists()


def test_oversize_rejected():
    session=start()
    path='/api/sessions/'+session['session_id']+'/video'
    result=client.post(path,headers=auth(session),files={'video':('clip.mp4',b'\x00\x00\x00\x18ftypisom'+b'x'*(25*1024*1024),'video/mp4')})
    assert result.status_code == 413


def test_gym_presence_and_coach_registration_privacy(monkeypatch):
    from app import gym

    headers = {'X-TopTiger-Request': '1'}
    with TestClient(app, base_url='https://localhost') as member, TestClient(app, base_url='https://localhost') as coach:
        for browser, name in [(member, 'map-member'), (coach, 'map-coach')]:
            body = {'email': name + '@example.com', 'password': 'a long sample password',
                    'first_name': 'Private', 'last_name': name}
            assert browser.post('/api/auth/signup', json=body, headers=headers).status_code == 201
        round_path = '/api/auth/gym/progress/rounds/00000000-0000-4000-8000-000000000003'
        first_save = member.put(round_path, headers=headers)
        assert first_save.status_code == 200 and first_save.json()['rounds'] == 1
        assert len(first_save.json()['recent']) == 1
        assert member.put(round_path, headers=headers).json() == first_save.json()
        assert member.get('/api/auth/gym/progress').json() == first_save.json()
        assert coach.get('/api/auth/gym/progress').json() == {'rounds': 0, 'recent': []}
        assert first_save.json()['recent'][0]['quest'] == 'shadowboxing'
        level_path = '/api/auth/gym/progress/rounds/00000000-0000-4000-8000-000000000004?quest=level'
        level_save = member.put(level_path, headers=headers)
        assert level_save.status_code == 200 and level_save.json()['rounds'] == 2
        assert {entry['quest'] for entry in level_save.json()['recent']} == {'shadowboxing', 'level'}
        profile = {'ring_name': 'Map Tiger', 'tiger_type': '', 'finish': 'copper',
                   'experience': 'rookie', 'training_months': 2, 'goals': ['basics']}
        assert coach.put('/api/auth/gym/presence', json={'level': 1}, headers=headers).status_code == 409
        assert member.put('/api/auth/profile', json=profile, headers=headers).status_code == 200
        assert member.get('/api/auth/gym/registrations').status_code == 403
        assert member.put('/api/auth/gym/presence', json={'level': 3}).status_code == 403
        assert member.put('/api/auth/gym/presence', json={'level': 3}, headers=headers).status_code == 204
        tiger = next(row for row in coach.get('/api/auth/gym/presence').json()['tigers'] if row['name'] == 'Map Tiger')
        assert tiger == {'id': tiger['id'], 'name': 'Map Tiger', 'level': 3, 'finish': 'copper',
                         'experience': 'rookie', 'you': False}
        with connection() as db:
            db.execute("INSERT INTO coaches (member_id) SELECT id FROM members WHERE email='map-coach@example.com'")
        results = coach.get('/api/auth/gym/registrations').json()
        assert results['present'] >= 1
        registration = next(row for row in results['members'] if row['email'] == 'map-member@example.com')
        assert registration['level'] == 3 and registration['registered_at']
        route = '/api/auth/gym/tigers/' + tiger['id']
        assert member.get(route).json() == {
            'bouts': 0, 'record': {'win': 0, 'loss': 0, 'draw': 0},
        }
        assert member.post(route + '/bouts', json={'outcome': 'win'}, headers=headers).status_code == 403
        assert coach.post(route + '/bouts', json={'outcome': 'win'}, headers=headers).status_code == 204
        assert member.get(route).json()['record']['win'] == 1
        assert coach.post(route + '/invite', headers=headers).status_code == 409
        assert coach.put('/api/auth/profile', json={**profile, 'ring_name': 'Map Coach'}, headers=headers).status_code == 200
        assert coach.put('/api/auth/gym/presence', json={'level': 2}, headers=headers).status_code == 204
        assert coach.post(route + '/invite', headers=headers).status_code == 204
        assert coach.post(route + '/invite', headers=headers).status_code == 409
        invite = member.get('/api/auth/gym/invites').json()[0]
        assert invite['incoming'] and invite['name'] == 'Map Coach'
        reply = '/api/auth/gym/invites/' + invite['id']
        assert coach.put(reply, json={'status': 'accepted'}, headers=headers).status_code == 409
        assert member.put(reply, json={'status': 'accepted'}, headers=headers).status_code == 204
        assert coach.get('/api/auth/gym/invites').json()[0]['status'] == 'accepted'
        assert coach.put(reply, json={'status': 'cancelled'}, headers=headers).status_code == 204
        assert member.get('/api/auth/gym/invites').json()[0]['status'] == 'cancelled'
        assert coach.post(route + '/invite', headers=headers).status_code == 204
        resent = member.get('/api/auth/gym/invites').json()[0]
        assert resent['status'] == 'pending' and resent['id'] != invite['id']
        assert member.put(reply, json={'status': 'accepted'}, headers=headers).status_code == 409
        other_tiger = next(row for row in member.get('/api/auth/gym/presence').json()['tigers'] if not row['you'])
        assert member.post('/api/auth/gym/tigers/' + other_tiger['id'] + '/invite', headers=headers).status_code == 204
        reverse = next(row for row in coach.get('/api/auth/gym/invites').json() if row['incoming'])
        assert coach.put('/api/auth/gym/invites/' + reverse['id'], json={'status': 'declined'}, headers=headers).status_code == 204
        for browser in (member, coach):
            assert all(row['id'] != reverse['id'] for row in browser.get('/api/auth/gym/invites').json())
        assert member.post('/api/auth/gym/tigers/' + other_tiger['id'] + '/invite', headers=headers).status_code == 204
        resent = next(row for row in coach.get('/api/auth/gym/invites').json() if row['incoming'])
        assert resent['status'] == 'pending' and resent['id'] != reverse['id']
        resent_reply = '/api/auth/gym/invites/' + resent['id']
        assert coach.put(resent_reply, json={'status': 'accepted'}, headers=headers).status_code == 204
        assert coach.put(resent_reply, json={'status': 'cancelled'}, headers=headers).status_code == 204
        assert next(row for row in member.get('/api/auth/gym/invites').json() if not row['incoming'])['status'] == 'cancelled'
        assert member.delete('/api/auth/gym/presence', headers=headers).status_code == 204
        assert all(row['id'] != tiger['id'] for row in coach.get('/api/auth/gym/presence').json()['tigers'])
        assert member.put('/api/auth/gym/presence', json={'level': 2}, headers=headers).status_code == 204
        import time
        future = int(time.time()) + gym.VISIT_SECONDS + 1
        monkeypatch.setattr(gym, 'time', type('Future', (), {'time': staticmethod(lambda: future)}))
        assert all(row['name'] != 'Map Tiger' for row in coach.get('/api/auth/gym/presence').json()['tigers'])


def test_store_pass_checkout_and_signed_payment_confirmation(monkeypatch):
    import hashlib
    import hmac
    import json
    import time
    from uuid import uuid4
    from app import store

    monkeypatch.delenv('TOPTIGER_STORE_CATALOG', raising=False)
    headers = {'X-TopTiger-Request': '1'}
    order_id = str(uuid4())
    cart = {'attempt': order_id, 'items': [{'id': 'monthly-membership', 'quantity': 1}]}
    route = '/api/auth/store'
    with TestClient(app, base_url='https://localhost') as member:
        assert member.get(route + '/catalog').status_code == 401
        assert member.post('/api/auth/signup', headers=headers, json={
            'email': 'store-buyer@example.com', 'password': 'a long sample password',
            'first_name': 'Store', 'last_name': 'Buyer',
        }).status_code == 201
        assert member.get(route + '/catalog').json()['demo']
        assert member.post(route + '/checkout', headers=headers, json=cart).status_code == 503
        monkeypatch.setenv('TOPTIGER_STORE_CATALOG', json.dumps(store.DEMO_PRODUCTS))
        monkeypatch.setenv('TOPTIGER_STRIPE_SECRET_KEY', 'sk_test_fake')
        monkeypatch.setenv('TOPTIGER_STRIPE_PUBLISHABLE_KEY', 'pk_test_fake')
        monkeypatch.setenv('TOPTIGER_STRIPE_WEBHOOK_SECRET', 'whsec_fake')
        monkeypatch.setenv('TOPTIGER_STORE_ORIGIN', 'https://localhost')
        stripe = MagicMock()
        stripe.return_value.json.return_value = {'id': 'cs_test_pass', 'client_secret': 'client-test'}
        monkeypatch.setattr(store.httpx, 'post', stripe)
        assert member.post(route + '/checkout', headers=headers, json=cart).status_code == 200
        assert stripe.call_args.kwargs['data']['mode'] == 'subscription'
        assert stripe.call_args.kwargs['data']['line_items[0][price_data][unit_amount]'] == 20000
        assert member.get(route + '/orders').json()[0]['status'] == 'pending'
        webhook = '/api/store/stripe-webhook'
        payload = json.dumps({'type': 'checkout.session.completed', 'livemode': False, 'data': {'object': {
            'id': 'cs_test_pass', 'payment_status': 'paid', 'currency': 'usd', 'amount_total': 20000,
            'metadata': {'order_id': order_id},
        }}}).encode()
        assert member.post(webhook, content=payload).status_code == 400
        timestamp = str(int(time.time()))
        signature = hmac.new(b'whsec_fake', timestamp.encode() + b'.' + payload, hashlib.sha256).hexdigest()
        for _ in range(2):
            assert member.post(webhook, content=payload, headers={'Stripe-Signature': f't={timestamp},v1={signature}'}).status_code == 200
        assert member.get(route + '/orders').json()[0]['status'] == 'paid'


def test_event_giveaway_personal_codes_and_membership_independence():
    import time
    from app import giveaways

    route = '/api/auth/giveaways'
    headers = {'X-TopTiger-Request': '1'}
    now = int(time.time())
    with TestClient(app, base_url='https://localhost') as attendee, TestClient(app, base_url='https://localhost') as other:
        assert attendee.get(route).status_code == 401
        for index, browser in enumerate((attendee, other)):
            assert browser.post('/api/auth/signup', headers=headers, json={
                'email': f'giveaway-{index}@example.com', 'password': 'a long sample password',
                'first_name': 'Event', 'last_name': 'Attendee',
            }).status_code == 201
        with connection() as con:
            con.execute("UPDATE members SET registered_at='2020-01-01T00:00:00Z' WHERE email='giveaway-0@example.com'")
            codes = giveaways.create_campaign(con, 'launch-test', 'Launch Giveaway', 'Gym gear', 'Test rules', now - 5, now + 60, 50)
            future = giveaways.create_campaign(con, 'future-test', 'Future', 'Gym gear', 'Test rules', now + 60, now + 120, 1)
        assert len(set(codes)) == 50
        assert attendee.get(route).json() == {'entries': []}
        assert attendee.post(route + '/preview', headers=headers, json={'code': future[0]}).status_code == 404
        assert attendee.post(route + '/preview', headers=headers, json={'code': codes[0].lower()}).json()['title'] == 'Launch Giveaway'
        assert attendee.post(route + '/redeem', headers=headers, json={'code': codes[0], 'accept_rules': False}).status_code == 422
        body = {'code': codes[0], 'accept_rules': True}
        assert attendee.post(route + '/redeem', headers=headers, json=body).status_code == 200
        assert attendee.post(route + '/redeem', headers=headers, json=body).status_code == 200
        assert len(attendee.get(route).json()['entries']) == 1
        assert other.get(route).json() == {'entries': []}
        assert other.post(route + '/redeem', headers=headers, json=body).status_code == 404
        other_code = {'code': codes[1], 'accept_rules': True}
        assert attendee.post(route + '/redeem', headers=headers, json=other_code).status_code == 409
        assert other.post(route + '/redeem', headers=headers, json=other_code).status_code == 200
        with connection() as con:
            con.execute("UPDATE giveaway_campaigns SET closed_at=? WHERE id='launch-test'", (now,))
        assert other.post(route + '/preview', headers=headers, json={'code': codes[2]}).status_code == 404


def test_public_release_gate(monkeypatch):
    monkeypatch.setattr(main, 'PUBLIC_MVP', True)
    monkeypatch.setattr(main, 'PUBLIC_GYM', False)
    with TestClient(app, base_url='https://localhost') as browser:
        config = browser.get('/api/auth/release')
        assert config.json()['analysis'] is False and config.json()['gym'] is False
        assert len(config.headers['X-Request-ID']) == 32
        assert browser.get('/health/ready').json() == {'status': 'ready'}
        headers = {'X-TopTiger-Request': '1'}
        assert browser.post('/api/sessions', json={}, headers=headers).status_code == 404
        assert browser.post('/api/sessions/fake/video', files={'video': ('test.mp4', b'clip')}, headers=headers).status_code == 404
        assert browser.get('/api/auth/gym/presence').status_code == 404
        assert browser.get('/api/auth/gym/progress').status_code == 401


def test_sentry_release_event_uses_allowlisted_fields():
    from app.telemetry import scrub_error_event

    event = {'release': 'rehearsal', 'request': {'data': 'private'}, 'user': {'email': 'private'},
             'tags': {'request_id': 'test-id', 'account': 'private'}, 'breadcrumbs': {'values': ['private']},
             'exception': {'values': [{'type': 'RuntimeError', 'value': 'private',
              'stacktrace': {'frames': [{'function': 'operation', 'lineno': 22, 'vars': {'token': 'private'}}]}}]}}
    assert scrub_error_event(event, None) == {
        'release': 'rehearsal', 'tags': {'request_id': 'test-id'}, 'exception': {
            'values': [{'type': 'RuntimeError', 'stacktrace': {'frames': [{'function': 'operation', 'lineno': 22}]}}],
        },
    }


def test_password_recovery_token_revokes_existing_session(monkeypatch):
    from app import member_auth

    for name in ('HOST', 'USER', 'PASSWORD', 'FROM'):
        monkeypatch.setenv('TOPTIGER_SMTP_' + name, 'test@example.com' if name == 'FROM' else 'test')
    monkeypatch.setenv('TOPTIGER_PUBLIC_ORIGIN', 'https://localhost')
    smtp = MagicMock()
    monkeypatch.setattr(member_auth.smtplib, 'SMTP_SSL', smtp)
    sent = smtp.return_value.__enter__.return_value.send_message

    def token():
        return sent.call_args.args[0].get_content().split('#')[-1].split('=', 1)[1].split()[0]

    headers = {'X-TopTiger-Request': '1'}
    old = {'email': 'recovery@example.com', 'password': 'a long sample password'}
    with TestClient(app, base_url='https://localhost') as browser, TestClient(app, base_url='https://localhost') as other:
        assert browser.post('/api/auth/signup', json={**old, 'first_name': 'Test', 'last_name': 'Recovery'}, headers=headers).status_code == 201
        verify = {'token': token()}
        assert browser.post('/api/auth/email/verify', json=verify, headers=headers).status_code == 204
        assert browser.post('/api/auth/email/verify', json=verify, headers=headers).status_code == 400
        assert browser.get('/api/auth/me').json()['email_verified']
        assert other.post('/api/auth/login', json=old, headers=headers).status_code == 200
        assert browser.post('/api/auth/password/request', json={'email': old['email']}, headers=headers).status_code == 204
        reset = {'token': token(), 'password': 'a different long password'}
        assert browser.post('/api/auth/password/reset', json=reset, headers=headers).status_code == 204
        assert other.get('/api/auth/me').status_code == 401
        assert browser.post('/api/auth/password/reset', json=reset, headers=headers).status_code == 400
        assert browser.post('/api/auth/login', json=old, headers=headers).status_code == 401
        assert browser.post('/api/auth/login', json={**old, 'password': reset['password']}, headers=headers).status_code == 200
