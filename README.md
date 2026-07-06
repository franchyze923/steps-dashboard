# steps-dashboard

Flask/gunicorn app that pulls daily step counts from Garmin Connect
(unofficial API via [garminconnect](https://github.com/cyberjunky/python-garminconnect)),
caches them in SQLite, and serves a dashboard at `/` plus JSON at `/api/steps`
and Prometheus metrics at `/metrics`.

![Steps dashboard](docs/screenshot.png)

A background thread syncs every `SYNC_INTERVAL_MINUTES` (default 60): the
first run backfills `BACKFILL_DAYS` (default 365), after that it re-fetches a
rolling `RESYNC_DAYS` window (default 7) so late watch syncs still land.

## Configuration (env)

| Var | Default | Purpose |
| --- | --- | --- |
| `DATA_DIR` | app dir | SQLite db (`steps.db`) location |
| `TOKEN_DIR` | `$DATA_DIR/garmin-tokens` | persisted Garmin OAuth tokens (~1yr) |
| `GARMIN_EMAIL` / `GARMIN_PASSWORD` | — | used only when the token store is missing/expired |
| `SYNC_INTERVAL_MINUTES` | 60 | sync cadence |
| `BACKFILL_DAYS` | 365 | initial history pull |
| `RESYNC_DAYS` | 7 | rolling re-fetch window |

## MFA accounts

The in-cluster login is non-interactive. If the Garmin account has MFA, run
`python login_local.py` once (prompts for the code), then copy the resulting
`garmin-tokens/` directory to the pod's `/data` — see the docstring in that
file. Without MFA, just set `GARMIN_EMAIL`/`GARMIN_PASSWORD` and the app mints
its own tokens.

## Image

Pushed to `franchyze923/steps-dashboard:latest`. To update:

```sh
cd ~/repos/steps-dashboard
podman build -t franchyze923/steps-dashboard:latest .
podman push franchyze923/steps-dashboard:latest
kubectl rollout restart deploy/steps-dashboard -n steps-dashboard
```

## Run locally

```sh
GARMIN_EMAIL=... GARMIN_PASSWORD=... python app.py   # http://localhost:5000
```

Deployment manifests live in `frans-homelab/gitops/workloads/steps-dashboard/`.
