"""Gym pass checkout and Stripe-confirmed orders."""
import hashlib
import hmac
import json
import os
import time
from typing import Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from .db import connection
from .member_auth import require_member

router = APIRouter()
DEMO_PRODUCTS = [
    {'id': 'day-pass', 'name': 'Day Pass', 'description': 'A single visit to train at Top Tiger Team Boxing.', 'cents': 3000},
    {'id': 'monthly-membership', 'name': 'Monthly Membership', 'description': 'For members who want boxing to be part of their routine.', 'cents': 20000, 'billing': 'monthly'},
    {'id': 'personal-training', 'name': 'Personal Training', 'description': 'One-on-one training with a coach.', 'cents': 12000},
]


class Product(BaseModel):
    id: str = Field(pattern=r'^[a-z0-9-]{1,40}$')
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(max_length=200)
    cents: int = Field(ge=50, le=100000)
    billing: Literal['once', 'monthly'] = 'once'


class CartItem(BaseModel):
    id: str = Field(pattern=r'^[a-z0-9-]{1,40}$')
    quantity: int = Field(ge=1, le=10)


class Cart(BaseModel):
    attempt: UUID
    items: list[CartItem] = Field(min_length=1, max_length=1)


def init_store(con):
    con.execute('''CREATE TABLE IF NOT EXISTS store_orders (
        id TEXT PRIMARY KEY, member_id TEXT REFERENCES members(id) ON DELETE SET NULL,
        stripe_session TEXT UNIQUE, items_json TEXT NOT NULL, total INTEGER NOT NULL,
        status TEXT NOT NULL, created_at BIGINT NOT NULL
    )''')


def catalog():
    configured = os.getenv('TOPTIGER_STORE_CATALOG')
    try:
        products = TypeAdapter(list[Product]).validate_json(configured) if configured else []
    except ValidationError:
        raise HTTPException(503, 'The store catalog is unavailable.')
    if len({product.id for product in products}) != len(products):
        raise HTTPException(503, 'The store catalog is unavailable.')
    return {product.id: product for product in products}


def stripe_settings():
    secret = os.getenv('TOPTIGER_STRIPE_SECRET_KEY', '')
    public = os.getenv('TOPTIGER_STRIPE_PUBLISHABLE_KEY', '')
    webhook = os.getenv('TOPTIGER_STRIPE_WEBHOOK_SECRET', '')
    origin = os.getenv('TOPTIGER_STORE_ORIGIN', '').rstrip('/')
    if not all((secret, public, webhook, origin)):
        return None
    test = secret.startswith('sk_test_') and public.startswith('pk_test_')
    live = secret.startswith('sk_live_') and public.startswith('pk_live_') and origin.startswith('https://')
    if webhook.startswith('whsec_') and (test or live):
        return secret, public, webhook, origin, test
    return None


@router.get('/api/auth/store/catalog')
def list_catalog(member=Depends(require_member)):
    products = catalog()
    settings = stripe_settings()
    return {'products': list(products.values()) or DEMO_PRODUCTS, 'demo': not products,
            'checkout': bool(products and settings), 'test': bool(settings and settings[4])}


@router.get('/api/auth/store/orders')
def list_orders(member=Depends(require_member)):
    with connection() as con:
        rows = con.execute('''SELECT id,items_json,total,status,created_at FROM store_orders
            WHERE member_id=? AND stripe_session IS NOT NULL ORDER BY created_at DESC LIMIT 20''',
                           (member['id'],)).fetchall()
    return [{'id': row['id'], 'items': json.loads(row['items_json']), 'total': row['total'],
             'status': row['status'], 'created_at': row['created_at']} for row in rows]


@router.post('/api/auth/store/checkout')
def checkout(body: Cart, member=Depends(require_member)):
    settings = stripe_settings()
    products = catalog()
    if not settings or not products:
        raise HTTPException(503, 'Checkout is not configured yet.')
    ids = [item.id for item in body.items]
    if any(product_id not in products for product_id in ids) or body.items[0].quantity != 1:
        raise HTTPException(422, 'Refresh your cart and try again.')
    items = [{'id': item.id, 'name': products[item.id].name, 'cents': products[item.id].cents,
              'quantity': item.quantity, 'billing': products[item.id].billing} for item in body.items]
    items_json = json.dumps(items)
    total = sum(item['cents'] * item['quantity'] for item in items)
    order_id = str(body.attempt)
    with connection() as con:
        con.execute('''INSERT INTO store_orders (id,member_id,items_json,total,status,created_at)
            VALUES (?,?,?,?,?,?) ON CONFLICT DO NOTHING''',
                    (order_id, member['id'], items_json, total, 'pending', int(time.time())))
        order = con.execute('SELECT member_id,items_json,status FROM store_orders WHERE id=?', (order_id,)).fetchone()
        if order['member_id'] != member['id'] or order['items_json'] != items_json or order['status'] != 'pending':
            raise HTTPException(409, 'Start a new checkout for this cart.')

    secret, public, _, origin, _ = settings
    fields = {
        'mode': 'subscription' if items[0]['billing'] == 'monthly' else 'payment',
        'ui_mode': 'embedded', 'redirect_on_completion': 'if_required',
        'return_url': origin + '/?tab=store&order=' + order_id,
        'customer_email': member['email'], 'metadata[order_id]': order_id,
        'payment_method_types[0]': 'card',
    }
    for index, item in enumerate(items):
        prefix = f'line_items[{index}]'
        fields.update({prefix + '[quantity]': item['quantity'],
                       prefix + '[price_data][currency]': 'usd',
                       prefix + '[price_data][unit_amount]': item['cents'],
                       prefix + '[price_data][product_data][name]': item['name']})
        if item['billing'] == 'monthly':
            fields[prefix + '[price_data][recurring][interval]'] = 'month'
    try:
        response = httpx.post('https://api.stripe.com/v1/checkout/sessions', data=fields,
                              headers={'Authorization': 'Bearer ' + secret, 'Idempotency-Key': order_id,
                                       'Stripe-Version': '2025-02-24.acacia'}, timeout=12)
        response.raise_for_status()
        stripe_session = response.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, 'Couldn’t open payment. Try again.')
    with connection() as con:
        con.execute('UPDATE store_orders SET stripe_session=? WHERE id=?',
                    (stripe_session['id'], order_id))
    return {'publishable_key': public, 'client_secret': stripe_session['client_secret'], 'order_id': order_id}


@router.post('/api/store/stripe-webhook')
async def stripe_webhook(request: Request):
    settings = stripe_settings()
    if not settings:
        raise HTTPException(503, 'Store webhook is unavailable.')
    payload = bytearray()
    async for chunk in request.stream():
        if len(payload) + len(chunk) > 262144:
            raise HTTPException(413, 'Webhook is too large.')
        payload.extend(chunk)
    parts = [part.partition('=') for part in request.headers.get('Stripe-Signature', '').split(',')]
    timestamp = next((value for key, _, value in parts if key == 't'), '')
    if not timestamp.isascii() or not timestamp.isdecimal() or len(timestamp) > 12 or abs(time.time() - int(timestamp)) > 300:
        raise HTTPException(400, 'Invalid webhook signature.')
    expected = hmac.new(settings[2].encode(), timestamp.encode() + b'.' + payload, hashlib.sha256).hexdigest()
    if not any(key == 'v1' and value.isascii() and hmac.compare_digest(value, expected) for key, _, value in parts):
        raise HTTPException(400, 'Invalid webhook signature.')
    try:
        event = json.loads(payload)
    except ValueError:
        raise HTTPException(400, 'Invalid webhook payload.')
    if event['livemode'] == settings[4]:
        raise HTTPException(400, 'Wrong payment mode.')
    session = event['data']['object']
    if event['type'] == 'checkout.session.completed' and session['payment_status'] == 'paid' and session.get('currency') == 'usd':
        order_id = (session.get('metadata') or {}).get('order_id')
        if order_id:
            with connection() as con:
                con.execute('''UPDATE store_orders SET status='paid'
                    WHERE id=? AND stripe_session=? AND total=? AND status='pending' ''',
                            (order_id, session['id'], session['amount_total']))
    if event['type'] == 'checkout.session.expired':
        with connection() as con:
            con.execute("UPDATE store_orders SET status='expired' WHERE stripe_session=? AND status='pending'",
                        (session['id'],))
    return {'received': True}
