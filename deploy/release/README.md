# Release environment setup

This Compose stack runs the web app in recording-only release mode. Use a different Compose project, hostname, database, and credentials for staging and production. The only externally published ports are Caddy's HTTP and HTTPS ports. Postgres and API metrics are internal. Gym is disabled unless explicitly released. The checkout and video analysis services are absent from the release configuration.

## Values for the deployment secret store

| Value | Purpose |
|---|---|
| `TOPTIGER_DOMAIN` | Approved public hostname. Point DNS at the chosen host before TLS verification. |
| `TOPTIGER_IMAGE`, `TOPTIGER_RELEASE` | Reviewed registry image digest and matching Git commit or release identifier. |
| `TOPTIGER_ENVIRONMENT` | Set to `staging` or `production`. |
| `TOPTIGER_DB_PASSWORD`, `TOPTIGER_DATABASE_URL` | Unique Postgres password and percent-encoded connection URL. The bundled database hostname is `postgres`. |
| `TOPTIGER_SMTP_HOST`, `TOPTIGER_SMTP_PORT`, `TOPTIGER_SMTP_USER`, `TOPTIGER_SMTP_PASSWORD`, `TOPTIGER_SMTP_FROM` | Verified sender and an implicit-TLS SMTP service. Default port is 465. Keep the password in secrets and verify DNS and mail delivery on the chosen provider. |
| `TOPTIGER_SENTRY_DSN` | Server Sentry project DSN. Use a separate project or environment for staging. The app runs without it. |
| Grafana Cloud stack and scoped ingest credentials | Configure the collector separately. Limit ingest permissions, keep internal metrics off the public edge, and verify payload scrubbing before connecting production. |

Avoid placing credentials in the repo, chat, or Jira. Pass a protected environment file to Compose. Run `docker compose --env-file <environment-file> -p toptiger-staging -f deploy/release/compose.yml config --quiet` before deploying. Use the equivalent production project only after staging sign-off.

## Evidence to collect in staging

1. Confirm TLS, startup and public `/health`, private `/health/ready`, and public denial of `/metrics` and analysis endpoints.
2. Test signup verification and recovery with a real inbox. Test Safari and Home Screen recording and save on an iPhone.
3. Configure a redacting log collector. Trigger a staging failure and correlate its request ID to the API log and Sentry. Confirm no email address, reset token, code, photo, clip, cookie, or payment field arrives.
4. Confirm external uptime alerts reach the primary responder and backup. Check that the deployment version appears in logs and the incident ticket.
5. Use `pg_dump -Fc` or the hosting provider's encrypted backup service. Restore into an isolated database and compare account/program counts and representative records. Retain evidence of recovery duration and snapshot age. Protect the member data volume separately if migrating any pilot media.
6. Rehearse the immutable image rollback on staging. Keep the previous image digest and verify it is compatible with the post-deploy database before considering the rehearsal complete.
