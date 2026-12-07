# Deployment Guide (Local, Google Cloud Run & AWS)

## 1. Local Mode (Zero Cloud Setup — Free SQLite)

```bash
chmod +x start_web.sh
./start_web.sh
```

- Automatically creates `data/advisor.db` (SQLite WAL mode) and seeds your existing `data/portfolio.csv`, `data/watchlist.csv`, `data/cash.csv`, `data/options.csv`, `data/track_record/`, and recent `output/runs/` reports on first start.
- Open **http://localhost:3000** on your Mac, or **http://\<your-mac-ip\>:3000** on your phone (same Wi-Fi).
- Clicking **Run Advisor** spawns `worker.py` locally with `RUN_BACKEND=local`.

---

## 2. Free Cloud Database (Neon Free Tier PostgreSQL — \$0/mo)

1. Create a free project at [neon.tech](https://neon.tech) (0.5 GB Postgres, never pauses after 7 days of inactivity).
2. Copy the pooled connection string (`postgresql://user:pass@ep-xxx.neon.tech/neondb?sslmode=require`).
3. Optional one-time migration of your local CSVs & recent runs into Neon:
   ```bash
   DATABASE_URL="postgresql://..." uv run python db/seed.py --force
   ```

---

## 3. Single-Owner Auth Setup ("Locked Down to You Only")

1. In [Google Cloud Console → Credentials](https://console.cloud.google.com/apis/credentials), create an **OAuth 2.0 Client ID (Web application)**.
2. Set `AUTH_MODE=google`, `ENVIRONMENT=production`, and `ALLOWED_EMAILS=you@gmail.com` on `advisor-web`.
3. Generate two strong 32+ char secrets:
   ```bash
   openssl rand -hex 32   # AUTH_SECRET
   openssl rand -hex 32   # API_SHARED_SECRET
   openssl rand -hex 32   # CRON_SECRET
   ```
4. Both `advisor-web` and `advisor-api` **fail closed** on boot in `ENVIRONMENT=production` if `ALLOWED_EMAILS`, `AUTH_SECRET`, or `API_SHARED_SECRET` is missing or short.

---

## 4. Google Cloud Run Deployment (~\$0–\$2/mo Infra)

1. Store secrets in GCP Secret Manager:
   ```bash
   for NAME in DATABASE_URL API_SHARED_SECRET CRON_SECRET AUTH_SECRET GOOGLE_CLIENT_ID GOOGLE_CLIENT_SECRET GEMINI_API_KEY DEEPSEEK_API_KEY FINNHUB_API_KEY SERPER_API_KEY; do
     printf '%s' "${!NAME}" | gcloud secrets create "$NAME" --data-file=- 2>/dev/null || \
       printf '%s' "${!NAME}" | gcloud secrets versions add "$NAME" --data-file=-
   done
   ```
2. Grant `advisor-api`'s service account the **Cloud Run Developer** role (`roles/run.developer`) so it can trigger `advisor-worker`, and **Secret Manager Secret Accessor** (`roles/secretmanager.secretAccessor`).
3. Deploy everything with one script:
   ```bash
   export GCP_PROJECT_ID="your-project-id"
   export GCP_REGION="us-central1"
   export ALLOWED_EMAILS="you@gmail.com"
   bash deploy/gcp_deploy.sh
   ```
4. Add `<WEB_URL>/api/auth/callback` to your Google OAuth Client's Authorized Redirect URIs.
5. On your phone, open `<WEB_URL>` → **Add to Home Screen** for a native-like PWA.

### Optional Weekly Schedule (Cloud Scheduler — Free)
```bash
gcloud scheduler jobs create http portfolio-weekly-run \
  --location="$GCP_REGION" \
  --schedule="0 20 * * 0" \
  --time-zone="America/New_York" \
  --uri="${API_URL}/api/runs/scheduled" \
  --http-method=POST \
  --headers="Content-Type=application/json,Authorization=Bearer ${CRON_SECRET}" \
  --message-body='{"mode":"full_crew"}'
```

---

## 5. AWS Deployment Equivalent (Cloud-Agnostic — Zero Code Changes)

The exact same two Docker images (`Dockerfile.api` and `chat/web/Dockerfile`) and Neon `DATABASE_URL` run on AWS:

1. Push both images to **AWS ECR**.
2. Create an **ECS Fargate Task Definition** (`advisor-worker`, 2 vCPU / 4 GB, command `["uv", "run", "python", "worker.py"]`) with secrets injected from **AWS SSM Parameter Store**.
3. Deploy `advisor-api` on **AWS App Runner** (or ECS Service) with:
   - `ENVIRONMENT=production`
   - `RUN_BACKEND=aws_ecs`
   - `AWS_REGION`, `AWS_ECS_CLUSTER`, `AWS_ECS_TASK_DEF`, `AWS_ECS_SUBNETS`, `AWS_ECS_SECURITY_GROUPS`
   - IAM role allowing `ecs:RunTask` and `iam:PassRole`.
4. Deploy `advisor-web` on **AWS App Runner** (or **Vercel Free Tier** pointed at `BACKEND_API_URL`) with `AUTH_MODE=google`, `ALLOWED_EMAILS`, `AUTH_SECRET`, and `API_SHARED_SECRET`.
5. Schedule weekly runs via **AWS EventBridge Scheduler** targeting `POST ${API_URL}/api/runs/scheduled` with `CRON_SECRET` (or ECS `RunTask` directly).
