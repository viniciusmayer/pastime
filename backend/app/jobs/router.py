from __future__ import annotations

import hmac
import logging
import time
from datetime import timezone

from croniter import croniter
from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.auth.deps import require_admin
from app.config import get_settings
from app.database import get_db
from app.jobs.base import sanitize_log_text
from app.jobs.cloud_scheduler import (
    CloudSchedulerJobInfo,
    cloud_scheduler,
    dedicated_job_id_for_source,
)
from app.jobs.registry import get_extractor
from app.jobs.runner import cancel_job_run, enqueue_source_run, execute_job_run, reap_stale_job_runs
from app.models import DataSource, JobRun, User, utcnow
from app.schemas import (
    CloudSchedulerJobOut,
    DailySyncTriggerOut,
    DailySyncUpdateIn,
    DataSourceOut,
    DataSourceUpdateIn,
    JobRunOut,
    SchedulerOverviewOut,
)
from app.seed import DAILY_SYNC_CRON_PRESETS, compute_next_run, normalize_daily_sync_cron

router = APIRouter(prefix="/api/admin", tags=["admin-jobs"])
cron_router = APIRouter(prefix="/api/internal/cron", tags=["internal-cron"])
logger = logging.getLogger("pastime.jobs")


def _monotonic() -> float:
    return time.monotonic()


def _serialize_run(run: JobRun, source: DataSource | None = None) -> JobRunOut:
    return JobRunOut(
        id=run.id,
        source_id=run.source_id,
        source_code=source.code if source else (run.source.code if run.source else None),
        source_name=source.name if source else (run.source.name if run.source else None),
        trigger_type=run.trigger_type,
        status=run.status,
        items_processed=run.items_processed,
        items_created=run.items_created,
        items_updated=run.items_updated,
        log_output=run.log_output,
        error_message=run.error_message,
        started_at=run.started_at,
        finished_at=run.finished_at,
        created_at=run.created_at,
    )


def _serialize_scheduler_job(job: CloudSchedulerJobInfo) -> CloudSchedulerJobOut:
    return CloudSchedulerJobOut(
        job_id=job.job_id,
        schedule=job.schedule,
        time_zone=job.time_zone,
        state=job.state,
        uri=job.uri,
        attempt_deadline=job.attempt_deadline,
        last_attempt_time=job.last_attempt_time,
        schedule_time=job.schedule_time,
        last_status_code=job.last_status_code,
        last_status_ok=job.last_status_ok,
        last_status_message=job.last_status_message,
    )


def _serialize_source(db: Session, source: DataSource) -> DataSourceOut:
    try:
        api_key_configured = get_extractor(source.code).is_api_key_configured()
    except ValueError:
        api_key_configured = False

    recent_runs = list(
        db.scalars(
            select(JobRun)
            .where(JobRun.source_id == source.id)
            .order_by(desc(JobRun.created_at))
            .limit(5)
        ).all()
    )

    mode = source.scheduler_mode if source.scheduler_mode in ("daily_sync", "dedicated") else "daily_sync"
    return DataSourceOut(
        id=source.id,
        code=source.code,
        name=source.name,
        description=source.description,
        provides_ratings=source.provides_ratings or [],
        enabled=source.enabled,
        scheduler_mode=mode,
        cron_expression=source.cron_expression,
        config_json=source.config_json or {},
        api_key_configured=api_key_configured,
        last_run_at=source.last_run_at,
        last_status=source.last_status,
        next_run_at=source.next_run_at,
        recent_runs=[_serialize_run(r, source) for r in recent_runs],
    )


@router.get("/scheduler", response_model=SchedulerOverviewOut)
def get_cloud_scheduler_overview(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    if not cloud_scheduler.is_configured():
        return SchedulerOverviewOut(
            configured=False,
            project_id=settings.gcp_project_id or None,
            region=settings.gcp_region or None,
            alert_email=settings.alert_email,
        )

    try:
        jobs = cloud_scheduler.list_jobs()
    except Exception as exc:
        return SchedulerOverviewOut(
            configured=True,
            project_id=settings.gcp_project_id,
            region=settings.gcp_region,
            alert_email=settings.alert_email,
            error=f"Não foi possível consultar o Google Cloud Scheduler: {sanitize_log_text(exc)[:300]}",
        )

    source_codes = {s.code for s in db.scalars(select(DataSource)).all()}
    daily_name = settings.gcp_daily_sync_job_name.strip()
    daily_job: CloudSchedulerJobOut | None = None
    dedicated_map: dict[str, CloudSchedulerJobOut] = {}

    for job in jobs:
        serialized = _serialize_scheduler_job(job)
        if job.job_id == daily_name:
            daily_job = serialized
        else:
            for code in source_codes:
                if job.job_id == dedicated_job_id_for_source(code):
                    dedicated_map[code] = serialized
                    break

    return SchedulerOverviewOut(
        configured=True,
        project_id=settings.gcp_project_id,
        region=settings.gcp_region,
        total_jobs=len(jobs),
        daily_sync_job=daily_job,
        dedicated_jobs=dedicated_map,
        alert_email=settings.alert_email,
    )


@router.patch("/scheduler/daily-sync", response_model=CloudSchedulerJobOut)
def update_daily_sync_scheduler(
    payload: DailySyncUpdateIn,
    _admin: User = Depends(require_admin),
):
    settings = get_settings()
    if not cloud_scheduler.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Integração com Google Cloud Scheduler não está configurada neste ambiente.",
        )

    expr = payload.schedule.strip()
    if not croniter.is_valid(expr):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Expressão cron inválida: '{expr}'. Use o formato padrão de 5 campos (ex.: '0 6 * * *').",
        )

    if not settings.cron_secret.strip():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="CRON_SECRET não configurado no servidor.",
        )

    uri = f"{cloud_scheduler.target_base_url()}/api/internal/cron/tick"
    try:
        updated = cloud_scheduler.upsert_job(
            settings.gcp_daily_sync_job_name.strip(),
            schedule=expr,
            time_zone="UTC",
            uri=uri,
            cron_secret=settings.cron_secret.strip(),
            enabled=payload.enabled,
            attempt_deadline="900s",
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Erro ao atualizar job no Google Cloud Scheduler: {sanitize_log_text(exc)[:300]}",
        ) from exc

    return _serialize_scheduler_job(updated)


@router.post("/scheduler/daily-sync/run", response_model=DailySyncTriggerOut)
def trigger_daily_sync_scheduler(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    if cloud_scheduler.is_configured():
        try:
            job = cloud_scheduler.run_job_now(settings.gcp_daily_sync_job_name.strip())
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Erro ao disparar job no Google Cloud Scheduler: {sanitize_log_text(exc)[:300]}",
            ) from exc
        serialized = _serialize_scheduler_job(job)
        return DailySyncTriggerOut(
            mode="gcp",
            job=serialized,
            message=(
                f"Job '{serialized.job_id}' disparado no Google Cloud Scheduler! "
                "As fontes ativas e vencidas do cron genérico iniciarão em sequência."
            ),
        )

    # Local mode (without GCP Cloud Scheduler): chain all enabled daily_sync sources directly
    execute_inline = settings.job_execution_mode.strip().lower() == "inline"
    executed, skipped = _run_generic_daily_sync_chain(
        db,
        trigger_type="manual",
        triggered_by_user_id=admin.id,
        force_due=True,
        execute_inline=execute_inline,
    )
    if executed:
        verb = "executada(s)" if execute_inline else "enfileirada(s)"
        codes = ", ".join(item["code"] for item in executed)
        msg = f"Cron genérico disparado localmente: {len(executed)} fonte(s) {verb} em sequência ({codes})."
    else:
        msg = "Nenhuma fonte ativa e pronta para rodar no cron diário genérico."

    return DailySyncTriggerOut(
        mode="local",
        executed=executed,
        skipped=skipped,
        message=msg,
    )


@router.get("/sources", response_model=list[DataSourceOut])
def list_data_sources(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    reap_stale_job_runs(db)
    sources = list(db.scalars(select(DataSource).order_by(DataSource.id.asc())).all())
    return [_serialize_source(db, s) for s in sources]


@router.patch("/sources/{code}", response_model=DataSourceOut)
def update_data_source(
    code: str,
    payload: DataSourceUpdateIn,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    source = db.scalar(select(DataSource).where(DataSource.code == code))
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fonte de dados não encontrada.")

    prev_mode = source.scheduler_mode

    if payload.scheduler_mode is not None:
        source.scheduler_mode = payload.scheduler_mode

    if payload.cron_expression is not None:
        expr = payload.cron_expression.strip()
        if not croniter.is_valid(expr):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Expressão cron inválida: '{expr}'. Use o formato padrão de 5 campos (ex.: '0 3 * * *').",
            )
        if source.scheduler_mode == "daily_sync" and expr not in DAILY_SYNC_CRON_PRESETS:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    "Fontes no Cron Diário Genérico aceitam apenas os presets de frequência: "
                    + ", ".join(DAILY_SYNC_CRON_PRESETS)
                ),
            )
        source.cron_expression = expr
    elif source.scheduler_mode == "daily_sync" and source.cron_expression not in DAILY_SYNC_CRON_PRESETS:
        source.cron_expression = normalize_daily_sync_cron(source.cron_expression)

    if payload.enabled is not None:
        source.enabled = payload.enabled

    if payload.config_json is not None:
        merged = dict(source.config_json or {})
        merged.update(payload.config_json)
        source.config_json = merged

    source.next_run_at = compute_next_run(source.cron_expression, source.enabled)

    # Sync dedicated job in Google Cloud Scheduler when configured (production Cloud Run)
    if cloud_scheduler.is_configured():
        settings = get_settings()
        job_id = dedicated_job_id_for_source(source.code)
        try:
            if source.scheduler_mode == "dedicated":
                if not settings.cron_secret.strip():
                    raise RuntimeError("CRON_SECRET não configurado no servidor.")
                uri = f"{cloud_scheduler.target_base_url()}/api/internal/cron/run/{source.code}"
                cloud_scheduler.upsert_job(
                    job_id,
                    schedule=source.cron_expression,
                    time_zone="UTC",
                    uri=uri,
                    cron_secret=settings.cron_secret.strip(),
                    enabled=source.enabled,
                    attempt_deadline="900s",
                )
            elif prev_mode == "dedicated" and source.scheduler_mode == "daily_sync":
                cloud_scheduler.delete_job(job_id)
        except Exception as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Erro ao sincronizar job '{job_id}' no Google Cloud Scheduler: {sanitize_log_text(exc)[:300]}",
            ) from exc

    db.commit()
    db.refresh(source)
    return _serialize_source(db, source)


@router.post("/sources/{code}/run", response_model=JobRunOut, status_code=status.HTTP_202_ACCEPTED)
def trigger_source_run(
    code: str,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    reap_stale_job_runs(db)
    source = db.scalar(select(DataSource).where(DataSource.code == code))
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fonte de dados não encontrada.")

    active_run = db.scalar(
        select(JobRun).where(
            JobRun.source_id == source.id,
            JobRun.status.in_(["queued", "running"]),
        )
    )
    if active_run is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Já existe uma execução na fila ou em andamento para esta fonte.",
        )

    run = enqueue_source_run(db, source, trigger_type="manual", triggered_by_user_id=admin.id)
    if get_settings().job_execution_mode.strip().lower() == "inline":
        executed = execute_job_run(run.id, db=db)
        if executed is not None:
            run = executed
            db.refresh(run)
    return _serialize_run(run, source)


@router.get("/jobs/runs", response_model=list[JobRunOut])
def list_job_runs(
    source_code: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=200),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    reap_stale_job_runs(db)
    stmt = select(JobRun).order_by(desc(JobRun.created_at)).limit(limit)
    if source_code:
        src = db.scalar(select(DataSource).where(DataSource.code == source_code))
        if src is None:
            return []
        stmt = select(JobRun).where(JobRun.source_id == src.id).order_by(desc(JobRun.created_at)).limit(limit)

    runs = list(db.scalars(stmt).all())
    source_map = {s.id: s for s in db.scalars(select(DataSource)).all()}
    return [_serialize_run(r, source_map.get(r.source_id)) for r in runs]


@router.post("/jobs/runs/{run_id}/cancel", response_model=JobRunOut)
def cancel_admin_job_run(
    run_id: int,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    try:
        run = cancel_job_run(db, run_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Execução não encontrada.")
    source = db.scalar(select(DataSource).where(DataSource.id == run.source_id))
    return _serialize_run(run, source)


def _verify_cron_secret(
    x_cron_secret: str | None = Header(default=None, alias="X-Cron-Secret"),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> None:
    expected = get_settings().cron_secret.strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="CRON_SECRET não configurado no servidor.",
        )

    provided = (x_cron_secret or "").strip()
    if not provided and authorization and authorization.lower().startswith("bearer "):
        provided = authorization[7:].strip()

    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credencial de cron inválida.",
        )


def _is_source_due(source: DataSource, now) -> bool:
    if not source.enabled:
        return False
    if source.next_run_at is None:
        return True
    next_run = source.next_run_at
    if next_run.tzinfo is None:
        next_run = next_run.replace(tzinfo=timezone.utc)
    return next_run <= now


def _run_generic_daily_sync_chain(
    db: Session,
    *,
    trigger_type: str = "cron",
    triggered_by_user_id: str | None = None,
    force_due: bool = False,
    execute_inline: bool = True,
    time_budget_seconds: float | None = None,
) -> tuple[list[dict], list[dict]]:
    """
    Executes (or enqueues) enabled `daily_sync` sources sequentially in `DataSource.id` order.
    Sources configured as `dedicated` are always skipped so they run only on their own scheduler.
    When `execute_inline=True`, user rankings are recalculated once at the end of the chain
    if any source created or updated items.
    """
    reap_stale_job_runs(db)
    now = utcnow()
    chain_start = _monotonic()
    any_data_changed = False
    sources = list(db.scalars(select(DataSource).order_by(DataSource.id.asc())).all())
    executed: list[dict] = []
    skipped: list[dict] = []

    for source in sources:
        if not source.enabled:
            continue
        if source.scheduler_mode == "dedicated":
            skipped.append({"code": source.code, "reason": "dedicated_scheduler"})
            continue
        if not force_due and not _is_source_due(source, now):
            skipped.append({"code": source.code, "reason": "not_due"})
            continue

        try:
            if not get_extractor(source.code).is_api_key_configured():
                skipped.append({"code": source.code, "reason": "missing_api_key"})
                continue
        except ValueError:
            skipped.append({"code": source.code, "reason": "unknown_extractor"})
            continue

        active_run = db.scalar(
            select(JobRun).where(
                JobRun.source_id == source.id,
                JobRun.status.in_(["queued", "running"]),
            )
        )
        if active_run is not None:
            skipped.append({"code": source.code, "reason": "already_active"})
            continue

        if (
            execute_inline
            and time_budget_seconds is not None
            and time_budget_seconds > 0
            and (_monotonic() - chain_start) >= time_budget_seconds
        ):
            skipped.append({"code": source.code, "reason": "time_budget_exceeded"})
            continue

        run = enqueue_source_run(
            db,
            source,
            trigger_type=trigger_type,
            triggered_by_user_id=triggered_by_user_id,
        )
        finished = (
            (execute_job_run(run.id, db=db, recalculate_rankings=False) or run)
            if execute_inline
            else run
        )
        if execute_inline and (finished.items_created > 0 or finished.items_updated > 0):
            any_data_changed = True
        executed.append(
            {
                "code": source.code,
                "run_id": finished.id,
                "status": finished.status,
                "items_processed": finished.items_processed,
                "items_created": finished.items_created,
                "items_updated": finished.items_updated,
            }
        )

    if execute_inline and any_data_changed:
        from app.ranking.engine import recalculate_all_users_rankings

        logger.info("[daily_sync] Recalculando rankings personalizados dos usuários ativos (1x ao final da cadeia)...")
        users_updated = recalculate_all_users_rankings(db)
        logger.info("[daily_sync] Rankings recalculados para %s usuário(s).", users_updated)

    return executed, skipped


@cron_router.post("/tick")
def run_due_cron_sources(
    force: bool = Query(default=False),
    _auth: None = Depends(_verify_cron_secret),
    db: Session = Depends(get_db),
):
    """
    Endpoint acionado pelo Google Cloud Scheduler (`pastime-daily-sync`).
    Executa sequencialmente as fontes ativas do Cron Diário Genérico cujo `next_run_at` já venceu
    (ou todas as ativas do cron genérico se `force=true`), mantendo a CPU alocada no Cloud Run
    e permitindo que o Neon volte a scale-to-zero após terminar.
    """
    now = utcnow()
    executed, skipped = _run_generic_daily_sync_chain(
        db,
        trigger_type="cron",
        force_due=force,
        execute_inline=True,
        time_budget_seconds=float(get_settings().cron_tick_time_budget_seconds),
    )
    return {
        "checked_at": now.isoformat(),
        "executed": executed,
        "skipped": skipped,
    }


@cron_router.post("/run/{code}", response_model=JobRunOut)
def run_specific_cron_source(
    code: str,
    force: bool = Query(default=False),
    _auth: None = Depends(_verify_cron_secret),
    db: Session = Depends(get_db),
):
    """Permite ao Google Cloud Scheduler disparar uma fonte específica (ex.: imdb, tmdb, mdblist, omdb)."""
    reap_stale_job_runs(db)
    source = db.scalar(select(DataSource).where(DataSource.code == code))
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fonte de dados não encontrada.")
    if not source.enabled and not force:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Agendamento desta fonte está desativado.",
        )

    active_run = db.scalar(
        select(JobRun).where(
            JobRun.source_id == source.id,
            JobRun.status.in_(["queued", "running"]),
        )
    )
    if active_run is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Já existe uma execução ativa para esta fonte.",
        )

    run = enqueue_source_run(db, source, trigger_type="cron")
    finished = execute_job_run(run.id, db=db) or run
    db.refresh(finished)
    return _serialize_run(finished, source)
