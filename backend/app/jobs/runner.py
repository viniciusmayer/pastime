from __future__ import annotations

import logging
import traceback
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import SessionLocal
from app.jobs.base import sanitize_log_text
from app.jobs.registry import get_extractor
from app.models import DataSource, JobRun, utcnow
from app.seed import compute_next_run

logger = logging.getLogger("pastime.jobs")


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _persist_run_log(session: Session, job_run_id: int, run: JobRun, log_text: str) -> None:
    """
    Persists partial job logs during execution.
    On PostgreSQL, writes via an independent autocommit transaction so logs are
    immediately visible in the UI and survive process/timeout termination without
    interfering with the extractor's SQLAlchemy session transaction.
    """
    try:
        bind = session.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            with bind.begin() as conn:
                conn.execute(
                    update(JobRun)
                    .where(JobRun.id == job_run_id)
                    .values(log_output=log_text)
                )
        else:
            run.log_output = log_text
    except Exception:
        logger.debug("Não foi possível persistir log parcial do job %s", job_run_id, exc_info=True)


def _finalize_interrupted_source(db: Session, source: DataSource | None, now: datetime) -> None:
    if source is None:
        return
    if source.last_status in ("running", "queued", None):
        source.last_status = "failed"
        source.last_run_at = now
        source.next_run_at = compute_next_run(source.cron_expression, source.enabled)


def reap_stale_job_runs(db: Session, timeout_minutes: int | None = None) -> int:
    """
    Marks zombie `running` (or inline `queued`) JobRuns that exceeded `timeout_minutes`
    as `failed` and recalculates `next_run_at`, preventing permanent source lockouts
    after Cloud Run request timeouts or container restarts.
    """
    settings = get_settings()
    timeout = timeout_minutes if timeout_minutes is not None else settings.stale_job_timeout_minutes
    if timeout <= 0:
        return 0

    now = utcnow()
    cutoff = now - timedelta(minutes=timeout)
    reap_statuses = ["running", "queued"] if settings.job_execution_mode.strip().lower() == "inline" else ["running"]

    candidates = list(
        db.scalars(select(JobRun).where(JobRun.status.in_(reap_statuses))).all()
    )
    if not candidates:
        return 0

    reaped = 0
    for run in candidates:
        ref_time = _as_utc(run.started_at or run.created_at)
        if ref_time is None or ref_time > cutoff:
            continue

        msg = (
            f"Execução interrompida abruptamente (sem finalização após {timeout} min — "
            "possível timeout ou reinício do servidor)."
        )
        ts = now.strftime("%H:%M:%S")
        existing_log = (run.log_output or "").strip()
        suffix = f"[{ts}] [ERRO] {msg}"
        run.log_output = f"{existing_log}\n{suffix}" if existing_log else suffix
        run.status = "failed"
        run.error_message = msg
        run.finished_at = now

        source = db.scalar(select(DataSource).where(DataSource.id == run.source_id))
        _finalize_interrupted_source(db, source, now)
        reaped += 1
        logger.error(
            "JOB_RUN_FAILED source=%s run_id=%s trigger=%s reason=stale_timeout error=%s",
            source.code if source else run.source_id,
            run.id,
            run.trigger_type,
            msg,
        )

    if reaped > 0:
        db.commit()
    return reaped


def cancel_job_run(db: Session, job_run_id: int, reason: str | None = None) -> JobRun | None:
    """Manually cancels a queued or running JobRun so the source can be triggered again."""
    run = db.scalar(select(JobRun).where(JobRun.id == job_run_id))
    if run is None:
        return None
    if run.status not in ("queued", "running"):
        raise ValueError("Apenas execuções na fila ou em andamento podem ser canceladas.")

    now = utcnow()
    msg = reason or "Execução cancelada manualmente pelo administrador."
    ts = now.strftime("%H:%M:%S")
    existing_log = (run.log_output or "").strip()
    suffix = f"[{ts}] [CANCELADO] {msg}"

    run.status = "failed"
    run.error_message = msg
    run.log_output = f"{existing_log}\n{suffix}" if existing_log else suffix
    run.finished_at = now

    source = db.scalar(select(DataSource).where(DataSource.id == run.source_id))
    _finalize_interrupted_source(db, source, now)

    db.commit()
    db.refresh(run)
    return run


def execute_job_run(
    job_run_id: int,
    db: Session | None = None,
    *,
    recalculate_rankings: bool = True,
) -> JobRun | None:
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

        source_code = source.code
        source_name = source.name
        trigger_type = run.trigger_type
        run_id = run.id

        run.status = "running"
        run.started_at = utcnow()
        run.log_output = ""
        source.last_status = "running"
        session.commit()

        logs: list[str] = []

        def log_fn(msg: str) -> None:
            safe_msg = sanitize_log_text(msg)
            ts = utcnow().strftime("%H:%M:%S")
            line = f"[{ts}] {safe_msg}"
            logs.append(line)
            logger.info("[%s] %s", source_code, safe_msg)
            _persist_run_log(session, run_id, run, "\n".join(logs))

        try:
            extractor = get_extractor(source_code)
            log_fn(f"Iniciando extração da fonte '{source_name}' (trigger={trigger_type}).")
            result = extractor.run(session, source.config_json or {}, log_fn)

            run.items_processed = result.items_processed
            run.items_created = result.items_created
            run.items_updated = result.items_updated
            run.status = "partial" if result.partial else "success"
            run.finished_at = utcnow()

            if recalculate_rankings and (result.items_created > 0 or result.items_updated > 0):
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
                safe_err = sanitize_log_text(exc)[:2000]
                safe_tb = sanitize_log_text(traceback.format_exc())[:4000]
                run.status = "failed"
                run.error_message = safe_err
                logs.append(f"[ERRO] {safe_err}")
                logs.append(safe_tb)
                run.log_output = "\n".join(logs)
                run.finished_at = utcnow()
            if source is not None:
                source.last_run_at = utcnow()
                source.last_status = "failed"
                source.next_run_at = compute_next_run(source.cron_expression, source.enabled)
            session.commit()
            logger.error(
                "JOB_RUN_FAILED source=%s run_id=%s trigger=%s error=%s",
                source_code,
                job_run_id,
                trigger_type,
                sanitize_log_text(exc)[:500],
            )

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
