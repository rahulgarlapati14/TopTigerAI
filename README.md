# TopTigerAI

**Self-service AI boxing station — Release 5 infrastructure prototype (experimental GPU deployment configuration)**

TopTigerAI is a boxing-gym station and an engineering portfolio for Forward Deployed Engineering and inference infrastructure.

## What currently works

- Mobile-friendly gym station at `/` (optional `?station=demo-station`).
- Explicit adult recording consent and per-session random access tokens.
- MP4/WebM uploads up to 25 MB, header check, duplicate upload rejection.
- Persistent local SQLite sessions and private local video files.
- Separate worker processing queued sessions, reading video metadata using optional `ffprobe`.
- Polling of job status, deletion, Docker Compose, API tests.

**This release does not analyze boxing technique and is not production-ready. Do not pilot with real customer footage yet.**

## Run locally

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
# In a second terminal:
python -m app.worker
```

Visit http://localhost:8000 or run `docker compose up --build`.

Create an account to begin boxing setup. Returning members can sign in to recover their fighter
profile and latest video review. SQLite and PostgreSQL create the member tables automatically on
startup. Passwords use salted scrypt hashes. The app stores a hash of each eight-hour browser session
token and invalidates it on sign-out. Use HTTPS outside loopback development. The cloud pilot keeps
its existing Caddy access gate in front of member sign-in.

New video reviews require a member account. Existing station tools and the native pilot can still
use token-based reviews when `TOPTIGER_ALLOW_LEGACY_SESSIONS=1` is set on the API process in a
trusted test or pilot deployment. Previously issued tokens still work for their original unowned
reviews, including deletion. Member-owned reviews always require the owning browser session.

Accounts store an email, a name, and the fighter profile used to restore onboarding selections.
Age, measurements, meal logs, and timed-round progress stay in the page. Email verification and
password recovery are not connected to a mail service.

Review supports short clips and rounds of up to three minutes. When the pose model is configured,
results include experimental two-hand extension counts, pace, a seekable timeline, and prompts to
re-record dark or obscured clips. These estimates do not distinguish jab, cross, hook, or uppercut.
Review history summarizes the latest 100 reviews per member. When pilot video retention is enabled,
completed member summaries and notes remain after the video expires, until the member deletes them.

Members can share a clip with gym coaches or enter an eligible round on the leaderboard. Both
choices are off by default and can be revoked from the review. To grant coach access, confirm
the staff member’s account through your gym’s administrative process and insert its member ID in
`coaches(member_id)` in the database. Public signup cannot grant coach access.

To enable optional review notifications, configure `TOPTIGER_PUSH_PUBLIC_KEY` for the API and
`TOPTIGER_PUSH_PRIVATE_KEY` and `TOPTIGER_PUSH_SUBJECT` for the worker. Use a matching VAPID
key pair and a subject such as a `mailto:` contact for your gym. Notifications contain only a generic
completion message. The subscription stops being active when its sign-in expires or is signed out.
On iPhone, open the app from the Home Screen over HTTPS before enabling Web Push.

See the [delivery tracker](docs/delivery-tracker.md) for shipped features and open work.

## Tests

```bash
python -m pytest -q
```

## Architecture

Browser → FastAPI session/upload API → SQLite and local uploads → polling worker → status/result.

## Roadmap

1. Harden station authentication, uploads, PostgreSQL, S3-compatible storage, privacy, retention and job recovery.
2. Add controlled boxing-drill dataset, pose extraction and coach-validated technique feedback.
3. Add multi-tenant gym authorization, OIDC staff login, audit logs, Temporal review workflows and replay evaluation.
4. Add vLLM, Kubernetes/Helm, Prometheus/OpenTelemetry, GPU autoscaling, load tests and failure injection.
5. Conduct an opt-in gym pilot with product and operational metrics.

## Limitations

There is no production identity, tenant security, malware scanning, full media decoding validation, encrypted storage, automatic retention, or crash-resilient workflow recovery. The demo API must not be exposed to the public internet. Record only consenting adults with permission and no bystanders.

See the source files for implementation details.

## Release 2: Experimental pose analysis (optional)

For Safari on iPhone with cloud video processing, see the [iPhone cloud pilot](docs/ios-cloud-pilot.md).
See the [architecture map](docs/architecture/README.md) for the UI, API and workflows, database, and model-serving layers.

Use the [Windows PowerShell video analysis runbook](docs/windows-video-analysis.md) to enable the MediaPipe worker in Docker, with either the demo gateway or the existing NVIDIA GPU overlay. Base Compose runs in ingestion-only mode. To enable analysis in a native Python worker:

1. Install `pip install -r requirements-pose.txt`. The default Docker image does **not** bundle MediaPipe.
2. Obtain an approved **MediaPipe Pose Landmarker `.task` model** and comply with its licensing terms. See the [official Pose Landmarker guide](https://ai.google.dev/edge/mediapipe/solutions/vision/pose_landmarker/python).
3. Set `TOPTIGER_POSE_MODEL=/absolute/path/to/pose_landmarker_lite.task` in the worker process environment.
4. Restart the worker and record a stable, full-body shadowboxing drill, at most **60 seconds**. Select left or right lead arm on the station before starting.

The analyzer samples up to 10 frames/second, estimates 2D landmarks using MediaPipe Tasks, measures normalized lead-arm straightening, and counts extension-reset cycles with hysteresis. It abstains when too few pose landmarks are visible.

**Important:** Extension cycles are **not verified jab punches** and do not establish punch velocity, force, guard quality, or safe/correct technique. This is an experimental signal, not coach-approved feedback. Before a gym pilot, evaluate it against labeled footage across camera angles and users, and add coach review and privacy protections.

Run `python -m pytest -q` for the pure movement-logic unit tests (no MediaPipe required). Real video/model-asset integration has **not** been tested in CI.

**Infrastructure limitation:** SQLite plus the polling worker lacks job leasing and crash recovery. This prototype is not ready for exposure to real gym users or public internet traffic.


## Release 3: PostgreSQL, leased jobs, and Prometheus

### Run deployment locally (Docker)

```bash
docker compose up --build
```

API: http://localhost:8000 · API metrics: http://localhost:8000/metrics · Worker metrics: http://localhost:9101/metrics

The Docker setup uses **PostgreSQL 16**, a persistent database volume, and shared local video storage. It binds published service ports to localhost and uses deliberately insecure **development-only** database credentials. Do not deploy this Compose file onto a public server.

For Python development without Docker, SQLite remains the default:

```bash
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
# in another terminal
python -m app.worker
```

### Worker recovery behavior

- An atomic claim grants a 300-second lease to one worker.
- The worker refreshes its lease every 30 seconds while processing.
- A crashed worker's lease expires; another worker can claim its job.
- Completion checks the current worker ID, so an outdated worker cannot overwrite newer results.
- Processing exceptions queue a retry with a capped exponential delay, up to three attempts.
- After three attempts, jobs enter `failed` and remain inspectable by the session owner.
- Prometheus counters track claims, retries, successes and terminal failures. The API exports counts by job state.

### Verification

```bash
python -m pytest -q
```

The local tests cover expired-lease recovery, stale-worker protection, capped retries, and basic metrics privacy. The Windows runbook includes a smoke test for the PostgreSQL-backed Compose deployment.

### Production gaps

This is still an engineering prototype, not ready for live gym customers. There is no actual station authentication, secure multi-tenant isolation, encrypted object storage, media malware scanning, expiration-based deletion, durable job events, PostgreSQL migration tool, or LLM service. A real deployment needs secret management, authorized metrics access, video retention, safety review, worker resource limits, and meaningful video analysis evaluation. A lease permits **at-least-once execution**, not exactly-once execution; any external side effects must be made idempotent.


## Release 4: Inference Gateway (CPU mock / optional vLLM)

A standalone FastAPI gateway now exposes `POST /v1/feedback` with a **strict JSON schema**, internal bearer-token authentication, capped generation settings, and a fixed operator-configured vLLM upstream. It accepts structured pose observations only, **not raw boxing footage or identities**. The gateway provides `/health/live`, `/health/ready` and Prometheus `/metrics` endpoints. Metrics contain only static bounded-cardinality labels, never user text or session tokens.

### Run the gateway without a GPU

```bash
docker compose up --build
# Separate terminal:
curl -s http://127.0.0.1:8001/health/ready
curl -s -X POST http://127.0.0.1:8001/v1/feedback \
  -H 'Authorization: Bearer local-dev-gateway-key' \
  -H 'Content-Type: application/json' \
  -d '{"observations":{"lead_arm":"left","extension_cycle_candidates":3,"usable_frame_fraction":0.9,"duration_seconds":10,"technique_analyzed":false}}'
```

This default mode emits deterministic, conservative mock feedback. It makes **no LLM request** and requires no GPU. The worker will call the gateway only when experimental MediaPipe pose analysis is enabled; plain video-ingestion jobs remain unchanged. The gym station labels its feedback **experimental and not coach-reviewed**.

### Connect a real local vLLM instance

First serve an operator-selected, compatible instruction model using vLLM's OpenAI-compatible server, with the actual served model ID configured. Then set these deployment environment values in the `inference-gateway` service:

```text
TOPTIGER_INFERENCE_BACKEND=vllm
TOPTIGER_VLLM_URL=http://vllm:8000
TOPTIGER_VLLM_MODEL=<exact-model-id-served-by-vllm>
TOPTIGER_GATEWAY_KEY=<strong-internal-secret>
TOPTIGER_VLLM_API_KEY=<optional-upstream-auth-key>
```

The `vllm` hostname must resolve to an actual network-reachable vLLM service. **The Compose file does not provision any vLLM server, GPU, model weights, NVIDIA drivers, or Kubernetes resources.** Running in `vllm` mode without a live upstream will result in failed readiness and 503 inference responses.

For a local non-Docker gateway run:

```bash
TOPTIGER_GATEWAY_KEY=dev-secret uvicorn app.inference_gateway:app --port 8001
```

The gateway does not accept user-selected URLs or model names. vLLM transport failures return sanitized 503 errors without leaking upstream response bodies. A single retry can duplicate billed model work, so automatic inference retries are deliberately not implemented.

### Contract tests

```bash
python -m pytest -q tests/test_inference_gateway.py
```

The tests cover authentication, conservative mock output, missing-pose abstention, input limits, health endpoints, metrics, and rejection of vLLM output outside the allowed choices.

### Known limitations

This remains a local engineering prototype. The gateway excludes free-text notes from the model prompt. vLLM selects from an approved list of filming tips, and the gateway rejects other responses. The station shows measured observations separately and marks suggestions unreviewed. Any technique assessment would require ground-truth evaluation and coach review.


## Release 5: GPU vLLM deployment scaffolding and measurable load testing

- [GPU Docker Compose overlay](deploy/gpu/docker-compose.gpu.yml) — opt-in NVIDIA GPU serving, no exposed model port.
- [Kubernetes deployment manifests](deploy/kubernetes/) — vLLM Deployment/Service, authenticated gateway Deployment/Service, ConfigMap, internal NetworkPolicy, CPU gateway HPA, and optional KEDA-based vLLM scaling example.
- [Load-test harness](benchmarks/inference_load.py) — end-to-end latency percentiles, successful requests/sec and error counts, restricted to localhost.
- [Infrastructure runbook](docs/infrastructure-runbook.md) — prerequisites, commands, experiments, recovery checks, limits, and security gaps.
- [Static configuration tests](tests/test_infrastructure_configs.py).

### Local smoke test (no GPU)

```bash
docker compose up --build -d
curl http://127.0.0.1:8001/health/ready
python benchmarks/inference_load.py --requests 50 --concurrency 5
```

### Optional actual GPU inference

```bash
export TOPTIGER_GATEWAY_KEY='REPLACE_WITH_STRONG_SECRET'
docker compose -f docker-compose.yml -f deploy/gpu/docker-compose.gpu.yml up --build -d
python benchmarks/inference_load.py --requests 50 --concurrency 5
```

A real NVIDIA GPU, compatible drivers, NVIDIA Container Toolkit and available model weights are required. See the runbook for details. **No GPU inference, Kubernetes cluster, scaling event, or performance improvement has been verified yet.** The included load tester does not measure time-to-first-token or token throughput.

**Caution:** This is not a customer-ready gym product. Use dummy observations and consenting test footage only; do not expose the demo API or metrics to public networks.


## Release 6: GPU streaming benchmarks and fault-injection scripts

Two scripts are committed to help move from configuration to *measured* GPU engineering:

- [benchmarks/vllm_streaming.py](benchmarks/vllm_streaming.py): localhost-only
  streaming OpenAI-compatible vLLM load generation, with client-visible
  time-to-first-token, end-to-end latency, error rates and generated-token
  throughput (when usage metadata is available).
- [benchmarks/k8s_recovery.py](benchmarks/k8s_recovery.py): an explicit,
  **destructive** test of single-vLLM-pod deletion and replacement readiness.
  It requires a named Kubernetes context, a matching one-replica deployment
  and the confirmation phrase `DELETE_TEST_VLLM_POD`.
- [tests/test_gpu_experiments.py](tests/test_gpu_experiments.py): offline
  contract tests for statistics, SSE parsing, local-endpoint restrictions and
  failure-injection safety preconditions.

See [GPU benchmarking and recovery runbook](docs/infrastructure-runbook.md)
for an end-to-end operator checklist, commands, result templates and limits.

**No measured GPU inference numbers, production uptime, or actual crash recovery
results are claimed yet.** GPU experiments must run on an authorized dedicated
machine/cluster; the test files alone do not constitute execution.


## RTX 4050 laptop quick start

Have an RTX 4050 laptop GPU? Use the [RTX 4050 local setup guide](docs/rtx4050-local-setup.md)
and [low-VRAM vLLM overlay](deploy/gpu/docker-compose.rtx4050.yml).
It targets a 0.5B model, 1,024-token context, at most two sequences
and 70% GPU memory utilization. Windows users should use Docker Desktop
with WSL2 Linux containers. Check the actual VRAM with `nvidia-smi`.

The overlay is **configuration, not a successful GPU benchmark**.
Record measurements only after vLLM is actually running on the GPU.


## Windows RTX 4060: streaming TTFT + GPU utilization

The [RTX 4060 streaming benchmark guide](docs/rtx4060-streaming-benchmarks.md)
adds a **temporary localhost-only** vLLM endpoint through
[deploy/gpu/docker-compose.benchmark.yml](deploy/gpu/docker-compose.benchmark.yml).
It enables the existing `benchmarks/vllm_streaming.py` script to measure actual
streaming time-to-first-token and generated-token throughput without Kubernetes.

First verify `http://127.0.0.1:8001/health/ready` identifies
`"backend":"vllm"`; the mock backend does not measure GPU inference.
Use the documented cleanup step to remove raw vLLM port exposure after testing.
