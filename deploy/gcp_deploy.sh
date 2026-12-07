#!/usr/bin/env bash
# Deploy Portfolio Advisor to Google Cloud Run (Services + Job + Optional Scheduler).
#
# Prerequisites:
#   1. gcloud auth login && gcloud config set project "$GCP_PROJECT_ID"
#   2. Create secrets in GCP Secret Manager (see deploy/DEPLOY.md):
#        DATABASE_URL, API_SHARED_SECRET, CRON_SECRET, AUTH_SECRET,
#        GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET,
#        GEMINI_API_KEY, DEEPSEEK_API_KEY, FINNHUB_API_KEY, SERPER_API_KEY
#   3. Set required env vars before running:
#        export GCP_PROJECT_ID="your-gcp-project"
#        export GCP_REGION="us-central1"
#        export ALLOWED_EMAILS="you@gmail.com"
set -euo pipefail

: "${GCP_PROJECT_ID:?Set GCP_PROJECT_ID}"
: "${ALLOWED_EMAILS:?Set ALLOWED_EMAILS to your exact Google email}"
GCP_REGION="${GCP_REGION:-us-central1}"
REPO="${ARTIFACT_REPO:-portfolio-advisor}"
API_IMAGE="${GCP_REGION}-docker.pkg.dev/${GCP_PROJECT_ID}/${REPO}/advisor-api:latest"
WEB_IMAGE="${GCP_REGION}-docker.pkg.dev/${GCP_PROJECT_ID}/${REPO}/advisor-web:latest"

echo "1/5 Ensuring Artifact Registry repository '${REPO}' exists..."
gcloud artifacts repositories describe "$REPO" --location="$GCP_REGION" >/dev/null 2>&1 || \
  gcloud artifacts repositories create "$REPO" --repository-format=docker --location="$GCP_REGION"

echo "2/5 Building & pushing advisor-api (also powers advisor-worker) and advisor-web..."
gcloud builds submit --tag "$API_IMAGE" -f Dockerfile.api .
gcloud builds submit --tag "$WEB_IMAGE" ./chat/web

COMMON_SECRETS="DATABASE_URL=DATABASE_URL:latest,API_SHARED_SECRET=API_SHARED_SECRET:latest,CRON_SECRET=CRON_SECRET:latest,GEMINI_API_KEY=GEMINI_API_KEY:latest,DEEPSEEK_API_KEY=DEEPSEEK_API_KEY:latest,FINNHUB_API_KEY=FINNHUB_API_KEY:latest,SERPER_API_KEY=SERPER_API_KEY:latest"

echo "3/5 Deploying Cloud Run Job: advisor-worker..."
gcloud run jobs deploy advisor-worker \
  --region="$GCP_REGION" \
  --image="$API_IMAGE" \
  --command="uv" \
  --args="run,python,worker.py" \
  --cpu=2 --memory=2Gi --task-timeout=1800s --max-retries=0 \
  --set-env-vars="ENVIRONMENT=production,AUTO_SEED=false,CREWAI_DMN=1,REPORT_VIEWER=off" \
  --set-secrets="$COMMON_SECRETS"

echo "4/5 Deploying Cloud Run Service: advisor-api (locked down with API_SHARED_SECRET)..."
gcloud run deploy advisor-api \
  --region="$GCP_REGION" \
  --image="$API_IMAGE" \
  --cpu=1 --memory=1Gi --min-instances=0 --max-instances=2 \
  --allow-unauthenticated \
  --set-env-vars="ENVIRONMENT=production,AUTO_SEED=false,RUN_BACKEND=cloud_run_job,GCP_PROJECT_ID=${GCP_PROJECT_ID},GCP_REGION=${GCP_REGION},CLOUD_RUN_JOB_NAME=advisor-worker" \
  --set-secrets="$COMMON_SECRETS"

API_URL=$(gcloud run services describe advisor-api --region="$GCP_REGION" --format='value(status.url)')
echo "advisor-api URL: ${API_URL}"

echo "5/5 Deploying Cloud Run Service: advisor-web (Google OAuth allowlist: ${ALLOWED_EMAILS})..."
gcloud run deploy advisor-web \
  --region="$GCP_REGION" \
  --image="$WEB_IMAGE" \
  --cpu=1 --memory=512Mi --min-instances=0 --max-instances=2 \
  --allow-unauthenticated \
  --set-env-vars="ENVIRONMENT=production,AUTH_MODE=google,ALLOWED_EMAILS=${ALLOWED_EMAILS},BACKEND_API_URL=${API_URL},STOCK_AGENT_URL=${API_URL}/chat" \
  --set-secrets="API_SHARED_SECRET=API_SHARED_SECRET:latest,AUTH_SECRET=AUTH_SECRET:latest,GOOGLE_CLIENT_ID=GOOGLE_CLIENT_ID:latest,GOOGLE_CLIENT_SECRET=GOOGLE_CLIENT_SECRET:latest"

WEB_URL=$(gcloud run services describe advisor-web --region="$GCP_REGION" --format='value(status.url)')
gcloud run services update advisor-web --region="$GCP_REGION" --update-env-vars="APP_URL=${WEB_URL}" >/dev/null
gcloud run services update advisor-api --region="$GCP_REGION" --update-env-vars="ALLOWED_ORIGINS=${WEB_URL}" >/dev/null

echo ""
echo "Deployment complete!"
echo "  Web App URL: ${WEB_URL}"
echo "  Add this exact Redirect URI to your Google OAuth Client:"
echo "    ${WEB_URL}/api/auth/callback"
