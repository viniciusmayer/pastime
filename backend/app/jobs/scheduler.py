from __future__ import annotations

import logging

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import select

from app.database import SessionLocal
from app.jobs.runner import enqueue_source_run, execute_job_run
from app.models import DataSource, JobRun
from app.seed import compute_next_run, seed_initial_data

logger = logging.getLogger("imdbsurfer.scheduler")


class DynamicJobScheduler:
    """
    Runs APScheduler backed by the PostgreSQL `data_sources` table:
    - Syncs cron schedules dynamically whenever an admin edits them in the UI.
    - Polls queued JobRuns (triggered manually or by cron) and executes them sequentially.
    """

    def __init__(self) -> None:
        self.scheduler = BlockingScheduler(timezone="UTC")
        self._registered_crons: dict[str, str] = {}

    def _trigger_scheduled_source(self, source_code: str) -> None:
        with SessionLocal() as db:
            source = db.scalar(select(DataSource).where(DataSource.code == source_code))
            if source is None or not source.enabled:
                return
            active_run = db.scalar(
                select(JobRun).where(
                    JobRun.source_id == source.id,
                    JobRun.status.in_(["queued", "running"]),
                )
            )
            if active_run is not None:
                logger.info("Ignorando cron para '%s': já existe execução em andamento.", source_code)
                return
            run = enqueue_source_run(db, source, trigger_type="cron")
            logger.info("Job agendado enfileirado: source=%s run_id=%s", source_code, run.id)

    def sync_schedules(self) -> None:
        with SessionLocal() as db:
            sources = list(db.scalars(select(DataSource)).all())
            for source in sources:
                job_id = f"cron_{source.code}"
                if not source.enabled:
                    if self.scheduler.get_job(job_id):
                        self.scheduler.remove_job(job_id)
                        self._registered_crons.pop(source.code, None)
                        logger.info("Agendamento removido (desativado): %s", source.code)
                    if source.next_run_at is not None:
                        source.next_run_at = None
                    continue

                if self._registered_crons.get(source.code) != source.cron_expression or not self.scheduler.get_job(job_id):
                    try:
                        trigger = CronTrigger.from_crontab(source.cron_expression, timezone="UTC")
                        self.scheduler.add_job(
                            self._trigger_scheduled_source,
                            trigger=trigger,
                            args=[source.code],
                            id=job_id,
                            replace_existing=True,
                            max_instances=1,
                        )
                        self._registered_crons[source.code] = source.cron_expression
                        source.next_run_at = compute_next_run(source.cron_expression, True)
                        logger.info("Agendamento sincronizado: %s -> %s", source.code, source.cron_expression)
                    except Exception as exc:
                        logger.error("Expressão cron inválida para %s (%s): %s", source.code, source.cron_expression, exc)
            db.commit()

    def process_queued_runs(self) -> None:
        with SessionLocal() as db:
            queued_ids = list(
                db.scalars(
                    select(JobRun.id)
                    .where(JobRun.status == "queued")
                    .order_by(JobRun.created_at.asc())
                ).all()
            )
        for run_id in queued_ids:
            execute_job_run(run_id)

    def start(self) -> None:
        with SessionLocal() as db:
            seed_initial_data(db)

        self.sync_schedules()

        self.scheduler.add_job(
            self.sync_schedules,
            trigger="interval",
            seconds=30,
            id="internal_sync_schedules",
            replace_existing=True,
            max_instances=1,
        )
        self.scheduler.add_job(
            self.process_queued_runs,
            trigger="interval",
            seconds=5,
            id="internal_process_queue",
            replace_existing=True,
            max_instances=1,
        )

        logger.info("IMDBSurfer Worker iniciado e escutando agendamentos + fila de execuções.")
        self.scheduler.start()
