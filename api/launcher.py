"""Cloud-agnostic batch worker launcher.

Select backend via `RUN_BACKEND`:
  - local          (default) detached Python subprocess running `worker.py --run-id <id>`
  - cloud_run_job  Google Cloud Run Jobs v2 REST API using GCE metadata OAuth token
  - aws_ecs        AWS ECS Fargate `RunTask` via boto3
  - inline         background daemon thread (universal fallback for single-container hosts)
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("portfolio_api.launcher")


def _launch_local(run_id: str) -> dict:
    log_dir = ROOT / "output"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / f"worker_{run_id}.log"
    fh = log_file.open("ab")
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "worker.py"), "--run-id", run_id],
        cwd=str(ROOT),
        stdout=fh,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    return {"backend": "local", "pid": proc.pid, "log": str(log_file)}


def _launch_inline(run_id: str) -> dict:
    import worker

    t = threading.Thread(target=worker.execute_run, args=(run_id,), daemon=True, name=f"worker-{run_id}")
    t.start()
    return {"backend": "inline", "thread": t.name}


def _gcp_metadata_token() -> str:
    r = httpx.get(
        "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token",
        headers={"Metadata-Flavor": "Google"},
        timeout=5.0,
    )
    r.raise_for_status()
    return r.json()["access_token"]


def _launch_cloud_run_job(run_id: str) -> dict:
    project = os.environ["GCP_PROJECT_ID"]
    region = os.getenv("GCP_REGION", "us-central1")
    job_name = os.getenv("CLOUD_RUN_JOB_NAME", "advisor-worker")
    token = os.getenv("GCP_ACCESS_TOKEN") or _gcp_metadata_token()

    url = f"https://{region}-run.googleapis.com/v2/projects/{project}/locations/{region}/jobs/{job_name}:run"
    payload = {
        "overrides": {
            "containerOverrides": [
                {
                    "env": [{"name": "RUN_ID", "value": run_id}],
                }
            ]
        }
    }
    r = httpx.post(url, json=payload, headers={"Authorization": f"Bearer {token}"}, timeout=20.0)
    r.raise_for_status()
    data = r.json()
    return {"backend": "cloud_run_job", "execution": data.get("name", "")}


def _launch_aws_ecs(run_id: str) -> dict:
    import boto3

    ecs = boto3.client("ecs", region_name=os.getenv("AWS_REGION", "us-east-1"))
    cluster = os.environ["AWS_ECS_CLUSTER"]
    task_def = os.environ["AWS_ECS_TASK_DEF"]
    subnets = [s.strip() for s in os.environ["AWS_ECS_SUBNETS"].split(",") if s.strip()]
    sec_groups = [s.strip() for s in os.getenv("AWS_ECS_SECURITY_GROUPS", "").split(",") if s.strip()]
    container_name = os.getenv("AWS_ECS_CONTAINER_NAME", "advisor-worker")

    net_cfg: dict = {"subnets": subnets, "assignPublicIp": os.getenv("AWS_ECS_PUBLIC_IP", "ENABLED")}
    if sec_groups:
        net_cfg["securityGroups"] = sec_groups

    resp = ecs.run_task(
        cluster=cluster,
        launchType="FARGATE",
        taskDefinition=task_def,
        networkConfiguration={"awsvpcConfiguration": net_cfg},
        overrides={
            "containerOverrides": [
                {"name": container_name, "environment": [{"name": "RUN_ID", "value": run_id}]}
            ]
        },
    )
    tasks = resp.get("tasks") or []
    return {"backend": "aws_ecs", "task_arn": tasks[0].get("taskArn", "") if tasks else ""}


def launch_run(run_id: str) -> dict:
    backend = (os.getenv("RUN_BACKEND") or "local").strip().lower()
    log.info("Launching run %s via backend=%s", run_id, backend)
    if backend == "local":
        return _launch_local(run_id)
    if backend == "inline":
        return _launch_inline(run_id)
    if backend == "cloud_run_job":
        return _launch_cloud_run_job(run_id)
    if backend == "aws_ecs":
        return _launch_aws_ecs(run_id)
    raise ValueError(f"Unknown RUN_BACKEND={backend!r}. Expected local, inline, cloud_run_job, or aws_ecs.")
