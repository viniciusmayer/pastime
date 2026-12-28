from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import get_settings

logger = logging.getLogger("pastime.scheduler")

CLOUD_SCHEDULER_API_BASE = "https://cloudscheduler.googleapis.com/v1"
CLOUD_PLATFORM_SCOPE = "https://www.googleapis.com/auth/cloud-platform"


@dataclass
class CloudSchedulerJobInfo:
    job_id: str
    full_name: str
    schedule: str
    time_zone: str
    state: str  # "ENABLED" | "PAUSED" | "DISABLED" | "UPDATE_FAILED"
    uri: str
    attempt_deadline: str | None = None
    last_attempt_time: str | None = None
    schedule_time: str | None = None
    last_status_code: int | None = None
    last_status_ok: bool | None = None
    last_status_message: str | None = None


def dedicated_job_id_for_source(source_code: str) -> str:
    return f"pastime-{source_code.strip().lower()}"


def parse_scheduler_job(raw: dict[str, Any]) -> CloudSchedulerJobInfo:
    full_name = str(raw.get("name") or "")
    job_id = full_name.rsplit("/", 1)[-1] if "/" in full_name else full_name
    http_target = raw.get("httpTarget") or {}
    last_attempt_time = raw.get("lastAttemptTime")
    status_obj = raw.get("status") or {}
    raw_code = status_obj.get("code")

    if not last_attempt_time or raw_code == -1:
        last_status_code = None
        last_status_ok = None
        last_status_message = "Ainda não executado"
    elif raw_code in (None, 0):
        last_status_code = 0
        last_status_ok = True
        last_status_message = "OK"
    else:
        last_status_code = int(raw_code)
        last_status_ok = False
        last_status_message = str(status_obj.get("message") or f"Erro gRPC {last_status_code}")

    return CloudSchedulerJobInfo(
        job_id=job_id,
        full_name=full_name,
        schedule=str(raw.get("schedule") or ""),
        time_zone=str(raw.get("timeZone") or "UTC"),
        state=str(raw.get("state") or "UNKNOWN"),
        uri=str(http_target.get("uri") or ""),
        attempt_deadline=raw.get("attemptDeadline"),
        last_attempt_time=last_attempt_time,
        schedule_time=raw.get("scheduleTime"),
        last_status_code=last_status_code,
        last_status_ok=last_status_ok,
        last_status_message=last_status_message,
    )


class CloudSchedulerClient:
    """Lightweight REST client for Google Cloud Scheduler API v1 using Cloud Run ADC."""

    def is_configured(self) -> bool:
        settings = get_settings()
        return bool(settings.gcp_project_id.strip() and settings.gcp_region.strip())

    def _parent(self) -> str:
        settings = get_settings()
        return f"projects/{settings.gcp_project_id.strip()}/locations/{settings.gcp_region.strip()}"

    def _job_url(self, job_id: str) -> str:
        return f"{CLOUD_SCHEDULER_API_BASE}/{self._parent()}/jobs/{job_id}"

    def _get_auth_headers(self) -> dict[str, str]:
        import google.auth
        from google.auth.transport.requests import Request

        credentials, _project = google.auth.default(scopes=[CLOUD_PLATFORM_SCOPE])
        if not credentials.valid:
            credentials.refresh(Request())
        return {"Authorization": f"Bearer {credentials.token}"}

    def target_base_url(self) -> str:
        settings = get_settings()
        base = settings.gcp_cloud_run_url.strip() or settings.app_base_url.strip()
        return base.rstrip("/")

    def list_jobs(self) -> list[CloudSchedulerJobInfo]:
        if not self.is_configured():
            return []
        url = f"{CLOUD_SCHEDULER_API_BASE}/{self._parent()}/jobs"
        with httpx.Client(timeout=15.0, headers=self._get_auth_headers()) as client:
            resp = client.get(url)
            resp.raise_for_status()
            data = resp.json()
        return [parse_scheduler_job(item) for item in (data.get("jobs") or [])]

    def get_job(self, job_id: str) -> CloudSchedulerJobInfo | None:
        if not self.is_configured():
            return None
        with httpx.Client(timeout=15.0, headers=self._get_auth_headers()) as client:
            resp = client.get(self._job_url(job_id))
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            return parse_scheduler_job(resp.json())

    def upsert_job(
        self,
        job_id: str,
        *,
        schedule: str,
        time_zone: str = "UTC",
        uri: str,
        cron_secret: str,
        enabled: bool = True,
        attempt_deadline: str = "900s",
    ) -> CloudSchedulerJobInfo:
        if not self.is_configured():
            raise RuntimeError("Google Cloud Scheduler não está configurado (GCP_PROJECT_ID ausente).")

        full_name = f"{self._parent()}/jobs/{job_id}"
        body = {
            "name": full_name,
            "schedule": schedule.strip(),
            "timeZone": time_zone.strip() or "UTC",
            "attemptDeadline": attempt_deadline,
            "httpTarget": {
                "uri": uri,
                "httpMethod": "POST",
                "headers": {"X-Cron-Secret": cron_secret},
            },
        }

        with httpx.Client(timeout=15.0, headers=self._get_auth_headers()) as client:
            existing_resp = client.get(self._job_url(job_id))
            if existing_resp.status_code == 200:
                resp = client.patch(
                    self._job_url(job_id),
                    params={"updateMask": "schedule,timeZone,httpTarget,attemptDeadline"},
                    json=body,
                )
                resp.raise_for_status()
                job = parse_scheduler_job(resp.json())
            elif existing_resp.status_code == 404:
                create_url = f"{CLOUD_SCHEDULER_API_BASE}/{self._parent()}/jobs"
                resp = client.post(create_url, json=body)
                resp.raise_for_status()
                job = parse_scheduler_job(resp.json())
            else:
                existing_resp.raise_for_status()
                raise RuntimeError("Falha ao consultar job no Cloud Scheduler.")

            if enabled and job.state == "PAUSED":
                r = client.post(f"{self._job_url(job_id)}:resume", json={})
                r.raise_for_status()
                job = parse_scheduler_job(r.json())
            elif not enabled and job.state == "ENABLED":
                r = client.post(f"{self._job_url(job_id)}:pause", json={})
                r.raise_for_status()
                job = parse_scheduler_job(r.json())

        return job

    def delete_job(self, job_id: str) -> bool:
        if not self.is_configured():
            return False
        with httpx.Client(timeout=15.0, headers=self._get_auth_headers()) as client:
            resp = client.delete(self._job_url(job_id))
            if resp.status_code == 404:
                return False
            resp.raise_for_status()
            return True

    def run_job_now(self, job_id: str) -> CloudSchedulerJobInfo:
        if not self.is_configured():
            raise RuntimeError("Google Cloud Scheduler não está configurado.")
        with httpx.Client(timeout=15.0, headers=self._get_auth_headers()) as client:
            resp = client.post(f"{self._job_url(job_id)}:run", json={})
            resp.raise_for_status()
            return parse_scheduler_job(resp.json())


cloud_scheduler = CloudSchedulerClient()
