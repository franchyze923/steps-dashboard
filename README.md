# steps-dashboard

Flask/gunicorn app that shows daily step counts: it copies them from the
homelab's fitness database (Postgres, filled from Garmin's official Personal
API by the `garmin-sync` job), caches them in SQLite, and serves a dashboard
at `/` plus JSON at `/api/steps` and Prometheus metrics at `/metrics`.

It holds no Garmin credentials. Until 2026-12-18 it logged in to Garmin
Connect itself with email/password through the unofficial `garminconnect`
library; see git history.

![Steps dashboard](docs/screenshot.png)

A background thread syncs every `SYNC_INTERVAL_MINUTES` (default 60): the
first run copies `BACKFILL_DAYS` (default 365), after that it re-reads a
rolling `RESYNC_DAYS` window (default 7) so late watch syncs still land.
Data is only as fresh as the fitness database.

## Configuration (env)

| Var | Default | Purpose |
| --- | --- | --- |
| `DATA_DIR` | app dir | SQLite db (`steps.db`) location |
| `FITNESS_DB_URL` | — | read-only Postgres URL of the fitness database |
| `SYNC_INTERVAL_MINUTES` | 60 | sync cadence |
| `BACKFILL_DAYS` | 365 | initial history copy |
| `RESYNC_DAYS` | 7 | rolling re-read window |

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
FITNESS_DB_URL=postgres://fitness_ro:...@192.168.40.201:5432/fitness python app.py   # http://localhost:5000
```

Deployment manifests live in `frans-homelab/gitops/workloads/steps-dashboard/`.
