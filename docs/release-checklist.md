# TopTigerAI first public release

**Working target:** Thursday, December 24, 2026, based on a two-week window from December 10. Confirm the date and holiday coverage before announcing it. **AI video analysis:** separate release candidate in January 2027, with late January as a target subject to validation.

## Release scope

Launch the existing iPhone Safari web app with Home Screen install instructions. A native App Store launch requires a separate submission and review schedule. Keep signup and basic features available without payment. Start with accounts, onboarding, Profile, Corner, quests, programs, and camera recording. Enable Gym and Giveaways only after their launch checks pass. Default Store to preview until payments, member access, fulfillment, and cancellation are ready. Keep any browser-only features clearly labeled or hide them until saved behavior is ready.

**Recording recommendation:** capture, preview, retake, and save to the phone. Confirm whether the product needs private server-side recording storage before implementing it. The current Review flow submits a video for analysis, so hiding an AI button alone will not create a recording-only release. Keep uploads, analysis jobs, live pose estimates, punch leaderboards, model endpoints, and analysis notifications disabled in production until their separate gates pass.

## Execution log

Codex owns the local implementation and verification. Release approval, on-call coverage, and production credentials still need named owners. Checked boxes require the completion evidence stated on each task.

| Tasks | Evidence in this working tree | Remaining gate |
|---|---|---|
| MVP-01–03 | Built the image locally and rehearsed public edge routing over trusted local TLS with Postgres-backed signup. Compose and Caddy configurations validate. Pilot settings still have their own configuration. | Confirm launch date, approve the reviewed image digest, and verify actual staging DNS, TLS and Postgres. |
| MVP-04–05 | Local camera picker, playback, retake, discard and save. The public release denies analysis requests and the release stack has no inference or analysis worker. Browser smoke testing verified local playback and discard with a synthetic clip. | Real iPhone Safari and Home Screen recording and save rehearsal. |
| MVP-06–08 | Store stays in preview in the release configuration. Gym is off by default. Giveaway access still requires a campaign code. | Agree the release feature list, privacy policy, and whether and when to run the event. |
| MVP-09 | Email verification and recovery screens, SMTP configuration points, and single-use expiring links. Simulated email tests verify replay rejection and revocation of existing sessions. | Connect a verified SMTP sender and test delivery and recovery with a real inbox. |
| MVP-10–17 | Private edge routing and readiness, secure headers, CI image build and Compose checks, Dependabot configuration, request IDs, redacted request logs, optional backend Sentry, and a profile-specific photo size limit. Restored a local Postgres backup and verified the test account. | Run a production-like permissions review, dependency and image security scans, connect and rehearse monitoring and encrypted backups, and test selfies on an iPhone. |
| MVP-22 | An isolated local preview accepted 50 fictional accounts from one source and stored all 50 giveaway entries. The fictional campaign was closed. | Repeat against staging with the real event networking and device matrix. |

See [release environment setup](../deploy/release/README.md) for the credential names and handoff checks.

## December 10–14 · Freeze scope and prepare staging

- [ ] MVP-01 | Highest | Product | Confirm launch date and distribution | Confirm public hostname, Safari/Home Screen versus App Store, one accountable release owner and backup, and support hours. Share the final feature list and holiday coverage.
- [ ] MVP-02 | Highest | Engineering | Assemble a release candidate from the current work | Review and merge the outstanding local changes through a PR, run CI, and pin an immutable build identifier. Record the commit deployed to staging and use the same build for production.
- [ ] MVP-03 | Highest | Engineering | Separate public and pilot deployment settings | Create staging and production with separate databases, storage, and secrets. Remove the shared pilot login from the public customer path while retaining member authentication and private admin access. Verify public DNS and HTTPS.
- [ ] MVP-04 | Highest | Engineering | Deliver recording without AI | On real iPhones, record, preview, discard or retake, and explicitly save or keep locally as approved. Verify denied camera access has a recovery path and that recording never creates an analysis job or sends clip or pose data to inference.
- [ ] MVP-05 | Highest | Engineering | Enforce disabled AI features on the server | Default model analysis off in production. Direct requests cannot run analysis or reach an inference service. Hide AI controls, live estimates, analysis notifications, and model-derived rankings. Keep inference services private and stop unneeded workers.
- [ ] MVP-06 | Highest | Product | Decide how public membership and Store work | Publish a free-feature list. Keep purchase buttons off unless each plan has server-enforced access, confirmed terms, receipts, cancellation, and gym redemption. Confirm how existing gym members are handled.
- [ ] MVP-07 | Highest | Product | Approve launch data and recording consent | Inventory fields and purpose. Minimum account details are name and email. Confirm whether age, weight, height, sex, selfie, and videos are necessary, optional, persisted, and who may view them. Agree age policy, retention, consent wording and version, account deletion, and a support contact. Review with counsel before public launch.
- [ ] MVP-08 | High | Product | Prepare the launch giveaway | Confirm rules, eligibility, deadline, prize, and draw owner before publishing. Generate 50 private codes only when ready. No membership or account-age condition. Test redemption, repeat attempts, close, private export, and winner contact. Leave campaign disabled until approved.
- [ ] MVP-09 | Highest | Engineering | Make signup and account recovery production-ready | Verify email ownership and password reset, expiry and single use of recovery links, email delivery, rate limits, secure cookies, sign-out, and generic account lookup errors. Demonstrate recovery with a real test inbox on staging.

## December 15–19 · Secure the release and make it observable

- [ ] MVP-10 | Highest | Engineering | Verify server-side permissions | Test unauthenticated, member, other-member, and coach access for accounts, photos, videos, programs, gym data, purchases, and giveaway entries. Audit coach grants. Ensure member and coach endpoints enforce scope on every request.
- [ ] MVP-11 | Highest | Operations | Lock down production infrastructure | Expose only the HTTPS edge and approved health endpoint. Keep Postgres, metrics, inference and admin endpoints private. Verify secure cookies, origin and CSRF checks, request limits, deployment MFA, least privilege, secret rotation, and a separate production service account.
- [ ] MVP-12 | High | Security | Add release security checks to GitHub Actions | Make tests and supported dependency, secret, and container scans part of release review. Enable Dependabot alerts where available. Review and resolve release-blocking findings, protect the release branch, and prevent secrets from entering build output.
- [ ] MVP-13 | Highest | Operations | Ship searchable, redacted logs | Collect structured API, edge, database and enabled worker logs. Include request ID, route template, status, duration, environment, and release version. Verify logs exclude passwords, session cookies, emails, photos, clips, giveaway codes and payment secrets. Set access and retention.
- [ ] MVP-14 | Highest | Operations | Capture browser and API errors | Set up Sentry with separated staging and production, release tagging, sensitive-data scrubbing, and session replay off. Trace an intentional staging error from display to request ID, stack trace and deploy version.
- [ ] MVP-15 | Highest | Operations | Add uptime, metrics, and paging | Set up public HTTPS probes and internal DB readiness. Track API 5xx and latency, signup and recording outcomes, host and DB resources, disk space and backup age. Test a staging outage alert to a primary and backup responder with a runbook link.
- [ ] MVP-16 | Highest | Operations | Back up and restore production data | Configure encrypted automated Postgres backups and separately protect any enabled media storage. Restore into an isolated environment, verify accounts and program data, record recovery time and data-loss window, and confirm recovery ownership.
- [ ] MVP-17 | High | Engineering | Fix and verify real selfie uploads | Reconcile the current account-request body cap with the accepted photo payload size. Test iPhone camera and library, replace, remove, oversized files, and cross-account visibility. Hide photo capture if it fails launch verification.
- [ ] MVP-18 | High | Engineering | Verify persisted member features | On two devices check signup, profile, training history and program resume, feedback, quests, and gym challenge state. For class plans and Fuel, either persist what the UI promises or clearly label them as session-only or hide them.
- [ ] MVP-19 | High | Engineering | Verify Gym controls and safekeeping | Check opt-in presence, expiration, check-out, member visibility, and sparring status across accounts. Clearly describe gym supervision and confirm no raw contact details or private photos show on the floor.
- [ ] MVP-20 | High | Engineering | Verify deletion and retention end to end | Test removal from profile and recording storage where enabled, account deletion, session revocation, backup lifecycle, and data shown on coach screens. Log deletion outcomes using internal references without sensitive data.

## December 20–23 · Rehearse with a small group

- [ ] MVP-21 | Highest | QA | Complete a real iPhone launch test | Test current and oldest supported iOS in Safari and Home Screen mode. Cover Instagram link handoff, login and reset, recording permissions, fresh install, poor network, denied permissions, safe areas, keyboard, accessibility, and logout after relaunch.
- [ ] MVP-22 | Highest | QA | Rehearse the 50-person event | Use fictional accounts for concurrent signup and reads, check-in, code preview and redemption, and the agreed recording path. Verify duplicate codes and entries stay blocked, rate limits do not block ordinary users sharing gym Wi-Fi, and logs remain usable.
- [ ] MVP-23 | Highest | Operations | Rehearse deploy, rollback and recovery | Run migrations on a staging copy, verify app and database compatibility, and redeploy the prior build without losing new accounts or entries. Practice switching off the affected feature or pausing signup, and document the database restore trigger.
- [ ] MVP-24 | High | Product | Prepare launch instructions and support | Test the QR code and Instagram link on phones. Prepare a one-page setup guide, camera permission help, giveaway code handout, support contact, privacy and terms links, and a short release announcement matching actual scope.
- [ ] MVP-25 | Highest | Product | Sign off on go or no-go | Require evidence for every Highest task, resolve security and privacy failures, confirm real iPhone flows and alert delivery, name the responder and backup, and confirm rollback. Disable any optional feature with an unresolved launch gate.

## Launch day and first 72 hours

- [ ] MVP-26 | Highest | Operations | Deploy and confirm production smoke tests | Deploy the approved build, verify TLS and health, sign up and recover a test account, check Profile and recording on an iPhone, and confirm AI stays off. Smoke-test only approved optional features before publishing the link.
- [ ] MVP-27 | Highest | Operations | Monitor the launch and triage incidents | Watch signup failures, 5xx responses, latency, disk and DB limits, and alert noise. Route outages and data exposure immediately. Capture timestamps, request IDs, build and mitigation in Jira without posting personal data.
- [ ] MVP-28 | High | Product | Review the first 72 hours | Review signup completion, recording starts and successes, giveaway entries, feedback, and incidents using aggregate counts. Confirm fixes and owners, and carry open tasks into the next release.

## January 2027 · Separate AI release

- [ ] AI-01 | High | Product | Agree model acceptance criteria and video consent | Set accuracy and failure thresholds and review consent, retention, opt-in coach sharing, and whether older clips can be analyzed. Require a fresh opt-in for any use outside the purpose already accepted.
- [ ] AI-02 | High | Engineering | Validate analysis on representative labeled clips | Test counts, classification, glanceable results, camera angles, light, occlusion, gloves, and iPhone files. Report false positives, missed punches, and when to ask for a retake.
- [ ] AI-03 | High | Operations | Prepare isolated workers and cost controls | Set queue limits, retry and timeout rules, private inference access, media expiry, worker telemetry, and a spending limit. Test a backlogged queue and kill switch.
- [ ] AI-04 | High | Product | Pilot the model and decide on rollout | Start with opted-in users, verify error, latency and usefulness targets, and assess feedback. Enable more accounts only after the pilot meets the agreed gates.

## Tool setup

| Need | Tool and first proof |
|---|---|
| Detect regressions before deployment | GitHub Actions with existing tests, Dependabot alerts, and code, secret and image checks supported by the repository plan. Protect the release branch and link the CI run to the release ticket. [Dependabot alerts](https://docs.github.com/en/code-security/concepts/supply-chain-security/dependabot-alerts) |
| Diagnose browser and server exceptions | Sentry with FastAPI and browser projects. Send a synthetic failure in staging and confirm alert, stack trace, request correlation, and redaction. [Sentry FastAPI](https://docs.sentry.io/platforms/python/integrations/fastapi/) |
| Keep logs and get an outage alert | Grafana Cloud with Alloy collecting redacted logs, Loki for search, private Prometheus metrics, and an external HTTPS check. Send paging to an owned channel and test it. [Alloy and Loki](https://grafana.com/docs/grafana-cloud/send-data/alloy/tutorials/send-logs-to-loki/) · [HTTPS checks](https://grafana.com/docs/grafana-cloud/observe-and-act/testing/synthetic-monitoring/create-checks/checks/http/) |
| Connect support to engineering | Jira labels `toptiger-mvp` and `toptiger-ai-january`. Add the release/build, time, request ID, operational impact, and sanitized evidence to each incident. [Jira CSV import](https://support.atlassian.com/jira-software-cloud/docs/import-data-into-an-existing-space-in-jira-using-csv/) |

**Initial alert settings to tune during staging:** page after two consecutive public HTTPS failures one minute apart, or sustained API 5xx above 2% with at least five errors in five minutes. Warn at 80% disk use or when the latest daily backup exceeds 26 hours. Alert separately for failed database readiness and high signup error counts. Check signal and notification delivery in rehearsal.

**Incident first actions:** record time, release and affected route. Use the request ID to compare edge logs, API logs and Sentry. Check recent deploys and DB health. Pause the affected feature where possible, or roll back the app. Restore data only when recovery requires it and the release owner approves. Log actions and verify the fix from a real device.

**Jira import:** use the accompanying CSV in the target Jira project. Map Summary, Description, Work Type, Priority, and Labels. Review the priority mapping before import. The descriptions contain suggested owner roles and completion checks. Assign people and due dates after confirming coverage. Import the CSV once to avoid duplicate tickets.
