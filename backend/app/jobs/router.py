from __future__ import annotations

from croniter import croniter
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.auth.deps import require_admin
from app.database import get_db
from app.jobs.registry import get_extractor
from app.jobs.runner import enqueue_source_run
from app.models import DataSource, JobRun, User
from app.schemas import DataSourceOut, DataSourceUpdateIn, JobRunOut
from app.seed import compute_next_run

router = APIRouter(prefix="/api/admin", tags=["admin-jobs"])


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

    return DataSourceOut(
        id=source.id,
        code=source.code,
        name=source.name,
        description=source.description,
        provides_ratings=source.provides_ratings or [],
        enabled=source.enabled,
        cron_expression=source.cron_expression,
        config_json=source.config_json or {},
        api_key_configured=api_key_configured,
        last_run_at=source.last_run_at,
        last_status=source.last_status,
        next_run_at=source.next_run_at,
        recent_runs=[_serialize_run(r, source) for r in recent_runs],
    )


@router.get("/sources", response_model=list[DataSourceOut])
def list_data_sources(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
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

    if payload.cron_expression is not None:
        expr = payload.cron_expression.strip()
        if not croniter.is_valid(expr):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Expressão cron inválida: '{expr}'. Use o formato padrão de 5 campos (ex.: '0 3 * * *').",
            )
        source.cron_expression = expr

    if payload.enabled is not None:
        source.enabled = payload.enabled

    if payload.config_json is not None:
        merged = dict(source.config_json or {})
        merged.update(payload.config_json)
        source.config_json = merged

    source.next_run_at = compute_next_run(source.cron_expression, source.enabled)
    db.commit()
    db.refresh(source)
    return _serialize_source(db, source)


@router.post("/sources/{code}/run", response_model=JobRunOut, status_code=status.HTTP_202_ACCEPTED)
def trigger_source_run(
    code: str,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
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
    return _serialize_run(run, source)


@router.get("/jobs/runs", response_model=list[JobRunOut])
def list_job_runs(
    source_code: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=200),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    stmt = select(JobRun).order_by(desc(JobRun.created_at)).limit(limit)
    if source_code:
        src = db.scalar(select(DataSource).where(DataSource.code == source_code))
        if src is None:
            return []
        stmt = select(JobRun).where(JobRun.source_id == src.id).order_by(desc(JobRun.created_at)).limit(limit)

    runs = list(db.scalars(stmt).all())
    source_map = {s.id: s for s in db.scalars(select(DataSource)).all()}
    return [_serialize_run(r, source_map.get(r.source_id)) for r in runs]
