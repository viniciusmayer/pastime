from __future__ import annotations

import logging
import traceback

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.jobs.registry import get_extractor
from app.models import DataSource, JobRun, utcnow
from app.seed import compute_next_run

logger = logging.getLogger("imdbsurfer.jobs")


def execute_job_run(job_run_id: int, db: Session | None = None) -> JobRun | None:
    """Executes a single queued JobRun, persists metrics/logs, and refreshes user rankings."""
    owns_session = db is None
    session = SessionLocal() if owns_session else db
    assert session is not None

    try:
        run = session.scalar(select(JobRun).where(JobRun.id == job_run_id))
        if run is None:
            return None
        if run.status not in ("queued",):
            return run

        source = session.scalar(select(DataSource).where(DataSource.id == run.source_id))
        if source is None:
            run.status = "failed"
            run.error_message = "Fonte de dados não encontrada."
            run.finished_at = utcnow()
            session.commit()
            return run

        run.status = "running"
        run.started_at = utcnow()
        source.last_status = "running"
        session.commit()

        logs: list[str] = []

        def log_fn(msg: str) -> None:
            ts = utcnow().strftime("%H:%M:%S")
            line = f"[{ts}] {msg}"
            logs.append(line)
            logger.info("[%s] %s", source.code, msg)

        try:
            extractor = get_extractor(source.code)
            log_fn(f"Iniciando extração da fonte '{source.name}' (trigger={run.trigger_type}).")
            result = extractor.run(session, source.config_json or {}, log_fn)

            run.items_processed = result.items_processed
            run.items_created = result.items_created
            run.items_updated = result.items_updated
            run.status = "partial" if result.partial else "success"
            run.finished_at = utcnow()

            if result.items_created > 0 or result.items_updated > 0:
                from app.ranking.engine import recalculate_all_users_rankings

                log_fn("Recalculando rankings personalizados dos usuários ativos...")
                users_updated = recalculate_all_users_rankings(session)
                log_fn(f"Rankings recalculados para {users_updated} usuário(s).")

            run.log_output = "\n".join(logs)
            source.last_run_at = run.finished_at
            source.last_status = run.status
            source.next_run_at = compute_next_run(source.cron_expression, source.enabled)
            session.commit()
        except Exception as exc:
            session.rollback()
            run = session.scalar(select(JobRun).where(JobRun.id == job_run_id))
            source = session.scalar(select(DataSource).where(DataSource.id == run.source_id)) if run else None
            if run is not None:
                run.status = "failed"
                run.error_message = str(exc)
                logs.append(f"[ERRO] {exc}")
                logs.append(traceback.format_exc())
                run.log_output = "\n".join(logs)
                run.finished_at = utcnow()
            if source is not None:
                source.last_run_at = utcnow()
                source.last_status = "failed"
                source.next_run_at = compute_next_run(source.cron_expression, source.enabled)
            session.commit()
            logger.exception("Falha na execução do job %s", job_run_id)

        return run
    finally:
        if owns_session:
            session.close()


def enqueue_source_run(
    db: Session,
    source: DataSource,
    *,
    trigger_type: str = "manual",
    triggered_by_user_id: str | None = None,
) -> JobRun:
    run = JobRun(
        source_id=source.id,
        trigger_type=trigger_type,
        triggered_by_user_id=triggered_by_user_id,
        status="queued",
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run
