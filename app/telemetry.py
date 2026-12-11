"""Process-local Prometheus instrumentation; API and worker expose separate endpoints."""
import json
import logging
import os
import time
from uuid import uuid4

from prometheus_client import Counter, Histogram, Gauge
from starlette.responses import JSONResponse

JOBS_CLAIMED = Counter('toptiger_jobs_claimed_total', 'Jobs claimed by workers')
JOBS_SUCCEEDED = Counter('toptiger_jobs_succeeded_total', 'Successfully finalized jobs')
JOBS_RETRIED = Counter('toptiger_jobs_retried_total', 'Jobs queued for another attempt')
JOBS_FAILED = Counter('toptiger_jobs_failed_total', 'Jobs permanently failed')
PROCESSING_SECONDS = Histogram('toptiger_processing_seconds', 'Job processing time in seconds', buckets=(0.1, 0.5, 1, 2, 5, 10, 30, 60, 120, 300))
SESSION_COUNTS = Gauge('toptiger_sessions', 'Sessions in each state', ['state'])
HTTP_REQUESTS = Counter('toptiger_http_requests_total', 'HTTP responses', ['method', 'route', 'status'])
HTTP_SECONDS = Histogram('toptiger_http_request_seconds', 'HTTP request duration', ['method', 'route'])
logger = logging.getLogger('uvicorn.error')


def scrub_error_event(event, _hint):
    # Allow only the information used to attribute and debug a release error.
    safe = {key: event[key] for key in ('event_id', 'timestamp', 'platform', 'level', 'release', 'environment')
            if key in event}
    values = []
    for error in event.get('exception', {}).get('values', ()):
        frames = [{key: frame[key] for key in ('module', 'function', 'lineno', 'in_app') if key in frame}
                  for frame in error.get('stacktrace', {}).get('frames', ())]
        values.append({'type': error.get('type', 'Error'), 'stacktrace': {'frames': frames}})
    safe['exception'] = {'values': values}
    request_id = event.get('tags', {}).get('request_id')
    if request_id:
        safe['tags'] = {'request_id': request_id}
    return safe


def configure_error_reporting():
    dsn = os.getenv('TOPTIGER_SENTRY_DSN')
    if not dsn:
        return
    import sentry_sdk
    sentry_sdk.init(dsn=dsn, environment=os.getenv('TOPTIGER_ENVIRONMENT', 'local'),
                    release=os.getenv('TOPTIGER_RELEASE'), send_default_pii=False,
                    max_request_body_size='never', include_local_variables=False,
                    traces_sample_rate=0, before_send=scrub_error_event)


async def observe_request(request, call_next):
    request_id = uuid4().hex
    started = time.monotonic()
    status = 500
    try:
        if os.getenv('TOPTIGER_SENTRY_DSN'):
            import sentry_sdk
            with sentry_sdk.isolation_scope() as scope:
                scope.set_tag('request_id', request_id)
                try:
                    response = await call_next(request)
                except Exception as exc:
                    sentry_sdk.capture_exception(exc)
                    response = JSONResponse({'detail': 'Unexpected server error.'}, status_code=500)
        else:
            response = await call_next(request)
        status = response.status_code
        response.headers['X-Request-ID'] = request_id
        return response
    except Exception:
        if os.getenv('TOPTIGER_REQUEST_LOGS') != '1':
            raise
        return JSONResponse({'detail': 'Unexpected server error.'}, status_code=500,
                            headers={'X-Request-ID': request_id})
    finally:
        elapsed = time.monotonic() - started
        route = getattr(request.scope.get('route'), 'path', None) or 'unmatched'
        method = request.method if request.method in {'GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'} else 'OTHER'
        HTTP_REQUESTS.labels(method, route, str(status)).inc()
        HTTP_SECONDS.labels(method, route).observe(elapsed)
        if os.getenv('TOPTIGER_REQUEST_LOGS') == '1':
            logger.info(json.dumps({'event': 'http_request', 'request_id': request_id, 'method': method,
                                    'route': route, 'status': status, 'duration_ms': round(elapsed * 1000),
                                    'release': os.getenv('TOPTIGER_RELEASE', 'local')}))
