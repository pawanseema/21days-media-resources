# GCP operations scripts

Idempotent scripts for Cloud Run infrastructure and deployments.  
Config lives in `config.env` (gitignored); copy from `config.env.example`.

## Naming convention

GCP resource names use the **`na21days-media-*`** prefix (must start with a letter for Artifact Registry).

| Resource | Name |
|----------|------|
| GCP project ID | `days-search-app` (existing project; do not rename) |
| Artifact Registry repo | `na21days-media` |
| Cloud Run service | `na21days-media-api` |
| GCS bucket | `na21days-media-chroma-days-search-app` |
| Runtime service account | `na21days-media-run` |
| Local Docker image tag | `na21days-media-api:local` |
| Image path | `us-central1-docker.pkg.dev/days-search-app/na21days-media/na21days-media-api:TAG` |

Repo folder / Git remote stay `21days-media-resources` (filesystem + GitHub); that is separate from GCP resource IDs.

## Quick start (first time)

```bash
cd /Users/pawansaxena/playpen/21days-media-resources
cp scripts/gcp/config.env.example scripts/gcp/config.env
# edit config.env if needed

gcloud auth login
gcloud config set project days-search-app

chmod +x scripts/gcp/*.sh
./scripts/gcp/bootstrap.sh
./scripts/gcp/verify.sh
./scripts/gcp/deploy.sh
./scripts/gcp/verify.sh --smoke
```

## Scripts

| Script | When to run |
|--------|-------------|
| `bootstrap.sh` | **Once per GCP project/env**, or after adding new infra. Creates APIs, Artifact Registry, GCS bucket, runtime SA, IAM, secrets, uploads Chroma. |
| `upload-chroma.sh` | After **local ingestion** changes (new videos indexed locally). |
| `deploy.sh` | Every **release** (app/code change). Builds image + deploys Cloud Run revision. Default `RUN_MAX_INSTANCES=1` (safer for Chroma on GCS FUSE). Sets `ENABLE_CHROMA_WRITES=false` (prod read-only). |
| `verify.sh` | After bootstrap or deploy; `--smoke` curls `/health`, `/api/ui-config`, `/api/videos/related`, and `/api/centers/*`. |

### SY Centers (local finder)

Credentials stay in Secret Manager (`sycenters-app-key`, `sycenters-access-token`). Locally put the Client Key / Access Token in gitignored `sycenters_app_key.txt` and `sycenters_access_token.txt`, then:

```bash
./scripts/gcp/bootstrap.sh --update-secrets --skip-chroma-upload
./scripts/gcp/deploy.sh
```

Smoke against a running service (local or Cloud Run):

```bash
# Nearby (GPS path) — San Jose area example
curl -sS "$BASE/api/centers/nearby?lat=37.3382&lng=-121.8863&radiusKm=50" | python3 -m json.tool | head

# City search (geocode q, then nearby — works even if no center is named after the city)
curl -sS "$BASE/api/centers/search?q=Tracy,%20CA&radiusKm=402" | python3 -m json.tool | head

# Detail (use an id from search/nearby)
curl -sS "$BASE/api/centers/485" | python3 -m json.tool | head
```

A successful nearby or search response proves the SY credentials and `/cache` refresh work.

## Long-term workflow

```
Local dev (venv + Flask/Gunicorn/Docker)
        │
        ▼
Playlist / video ingestion CLI  ──►  resources/chroma_free_store/
        │
        ▼
upload-chroma.sh  ──►  GCS bucket
        │
        ▼
deploy.sh  ──►  Artifact Registry image  ──►  Cloud Run revision
```

### Typical cadence

| Change type | What to run |
|-------------|-------------|
| New app code only | `./scripts/gcp/deploy.sh` |
| Chroma data updated locally | `./scripts/gcp/upload-chroma.sh` then `./scripts/gcp/deploy.sh` (deploy optional if only data changed) |
| Rotated API keys | Update local `*_api_key.txt`, then `./scripts/gcp/bootstrap.sh --update-secrets --skip-chroma-upload` then `./scripts/gcp/deploy.sh --no-build` |
| Rotated admin key | `./scripts/gcp/bootstrap.sh --update-secrets --skip-chroma-upload` (rotates admin secret only when combined with file updates; admin always rotates on `--update-secrets`) |
| New GCP environment (staging) | Copy `config.env` → `config.staging.env`, change `SERVICE`/`BUCKET`, run `bootstrap.sh` with `CONFIG_FILE=...` *(future: add env flag)* |
| Rollback bad deploy | `gcloud run services update-traffic SERVICE --to-revisions=PREVIOUS=100` |

### Keeping GCP in sync with development

1. **Infrastructure** (`bootstrap.sh`) — run rarely; safe to re-run (idempotent).
2. **Data** (`upload-chroma.sh`) — run when local Chroma changes; does not rebuild the app.
3. **Application** (`deploy.sh`) — run on every release; tags images with git SHA by default.
4. **Verification** (`verify.sh`) — run after any of the above.

### Image tags

`deploy.sh` defaults to `git rev-parse --short HEAD`. Override:

```bash
./scripts/gcp/deploy.sh --tag v1.2.0
```

### Redeploy without rebuild

```bash
./scripts/gcp/deploy.sh --tag v1.2.0 --no-build
```

### Keep one warm instance (min instances = 1)

Cold starts can make the mobile/web app look empty on the first API call. While
**iOS is in production** and testers are active, keep a warm instance:

1. In `scripts/gcp/config.env` (local, gitignored): `RUN_MIN_INSTANCES=1`
2. Deploy (or redeploy without rebuild): `./scripts/gcp/deploy.sh` / `--no-build`
3. Verify min instances (Knative annotations — `template.scaling` is often null):

```bash
gcloud run services describe na21days-media-api \
  --project=days-search-app \
  --region=us-central1 \
  --format='value(spec.template.metadata.annotations.autoscaling.knative.dev/minScale)'
```

Expect `1`. Max scale:

```bash
gcloud run services describe na21days-media-api \
  --project=days-search-app \
  --region=us-central1 \
  --format='value(spec.template.metadata.annotations.autoscaling.knative.dev/maxScale)'
```

Expect roughly **$30–50/month** idle cost for 1Gi memory with min instances 1.

When you later want scale-to-zero for cost, set `RUN_MIN_INSTANCES=0` and run
`./scripts/gcp/deploy.sh --no-build` again.

## bootstrap.sh options

```bash
./scripts/gcp/bootstrap.sh                      # full Phase 2 + Chroma upload
./scripts/gcp/bootstrap.sh --skip-chroma-upload   # infra + secrets only
./scripts/gcp/bootstrap.sh --update-secrets     # rotate secrets from local key files
```

## Prerequisites

- `gcloud` CLI authenticated
- Billing enabled on the GCP project
- Local venv with deps (for `browse_videos.py stats` before upload)
- `api_key.txt` and `openai_api_key.txt` at project root (first bootstrap only)

## Related docs

- [CLOUD_RUN_DEPLOYMENT_PLAN.md](../../docs/CLOUD_RUN_DEPLOYMENT_PLAN.md)
- [TESTING_GUIDE.md](../../TESTING_GUIDE.md)
