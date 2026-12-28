import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  BellRing,
  CheckCircle2,
  Clock,
  Cloud,
  KeyRound,
  Layers,
  Play,
  RefreshCw,
  Save,
  Shield,
  Terminal,
  Users,
  XCircle,
} from 'lucide-react';
import { api } from '../api/client';
import type {
  CloudSchedulerJob,
  DataSource,
  JobRun,
  SchedulerMode,
  SchedulerOverview,
  User,
} from '../types';

const CRON_PRESETS = [
  { label: 'Diário 03:00 UTC (00:00 BRT)', value: '0 3 * * *' },
  { label: 'Diário 05:00 UTC (02:00 BRT)', value: '0 5 * * *' },
  { label: 'Diário 06:00 UTC (03:00 BRT)', value: '0 6 * * *' },
  { label: 'Diário 06:30 UTC (03:30 BRT)', value: '30 6 * * *' },
  { label: 'A cada 6 horas', value: '0 */6 * * *' },
  { label: 'Semanal (Dom 04:00 UTC)', value: '0 4 * * 0' },
  { label: 'Mensal (Dia 1, 03:00 UTC)', value: '0 3 1 * *' },
];

const TIMEZONE_OPTIONS = [
  { value: 'UTC', label: 'UTC' },
  { value: 'America/Sao_Paulo', label: 'America/Sao_Paulo (BRT)' },
];

const STATUS_BADGE: Record<string, string> = {
  queued: 'bg-slate-600/30 text-slate-200 border-slate-500/40',
  running: 'bg-sky-500/20 text-sky-300 border-sky-400/40 animate-pulse',
  success: 'bg-emerald-500/20 text-emerald-300 border-emerald-400/40',
  partial: 'bg-amber-500/20 text-amber-300 border-amber-400/40',
  failed: 'bg-rose-500/20 text-rose-300 border-rose-400/40',
};

function formatDate(iso: string | null): string {
  if (!iso) return '—';
  return new Date(iso).toLocaleString('pt-BR', {
    day: '2-digit',
    month: '2-digit',
    year: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function formatDuration(startedAt: string | null, finishedAt: string | null): string | null {
  if (!startedAt) return null;
  const startMs = new Date(startedAt).getTime();
  const endMs = finishedAt ? new Date(finishedAt).getTime() : Date.now();
  if (Number.isNaN(startMs) || Number.isNaN(endMs) || endMs < startMs) return null;
  const totalSec = Math.floor((endMs - startMs) / 1000);
  if (totalSec < 60) return `${totalSec}s`;
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  if (mins < 60) return `${mins}m ${secs}s`;
  const hrs = Math.floor(mins / 60);
  return `${hrs}h ${mins % 60}m`;
}

function renderGcpJobStatusBadge(job: CloudSchedulerJob) {
  const isEnabled = job.state === 'ENABLED';
  return (
    <span
      className={`text-[11px] px-2 py-0.5 rounded-full border font-semibold uppercase ${
        isEnabled
          ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/35'
          : 'bg-amber-500/15 text-amber-300 border-amber-500/35'
      }`}
    >
      {isEnabled ? 'Ativo (GCP)' : job.state}
    </span>
  );
}

function renderGcpLastResultBadge(job: CloudSchedulerJob) {
  if (job.last_status_ok === true) {
    return (
      <span className="text-[11px] px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 font-medium">
        Último disparo: OK
      </span>
    );
  }
  if (job.last_status_ok === false) {
    return (
      <span
        title={job.last_status_message || undefined}
        className="text-[11px] px-2 py-0.5 rounded-full bg-rose-500/15 text-rose-300 border border-rose-500/35 font-medium"
      >
        Último disparo: {job.last_status_message || 'Erro'}
      </span>
    );
  }
  return (
    <span className="text-[11px] px-2 py-0.5 rounded-full bg-slate-700/40 text-slate-300 border border-slate-600/40 font-medium">
      Ainda não executado
    </span>
  );
}

interface SourceDraft {
  enabled: boolean;
  scheduler_mode: SchedulerMode;
  cron_expression: string;
  config_json: Record<string, unknown>;
}

export const AdminJobsPage: React.FC<{ currentUser: User }> = ({ currentUser }) => {
  const [sources, setSources] = useState<DataSource[]>([]);
  const [scheduler, setScheduler] = useState<SchedulerOverview | null>(null);
  const [dailyDraft, setDailyDraft] = useState<{
    schedule: string;
    time_zone: string;
    enabled: boolean;
  }>({ schedule: '0 6 * * *', time_zone: 'UTC', enabled: true });
  const [dailyDraftInitialized, setDailyDraftInitialized] = useState(false);
  const [savingDaily, setSavingDaily] = useState(false);
  const [runningDaily, setRunningDaily] = useState(false);

  const [runs, setRuns] = useState<JobRun[]>([]);
  const [users, setUsers] = useState<User[]>([]);
  const [drafts, setDrafts] = useState<Record<string, SourceDraft>>({});
  const [expandedRunId, setExpandedRunId] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [savingCode, setSavingCode] = useState<string | null>(null);
  const [triggeringCode, setTriggeringCode] = useState<string | null>(null);
  const [cancelingRunId, setCancelingRunId] = useState<number | null>(null);
  const [banner, setBanner] = useState<{ type: 'ok' | 'err'; text: string } | null>(null);

  const loadAll = useCallback(async () => {
    try {
      const [srcList, runList, userList, schedOverview] = await Promise.all([
        api.getDataSources(),
        api.getJobRuns(30),
        api.getUsers(),
        api.getSchedulerOverview().catch(() => null),
      ]);
      setSources(srcList);
      setRuns(runList);
      setUsers(userList);
      if (schedOverview) {
        setScheduler(schedOverview);
        if (schedOverview.daily_sync_job && !dailyDraftInitialized) {
          setDailyDraft({
            schedule: schedOverview.daily_sync_job.schedule,
            time_zone: schedOverview.daily_sync_job.time_zone || 'UTC',
            enabled: schedOverview.daily_sync_job.state === 'ENABLED',
          });
          setDailyDraftInitialized(true);
        }
      }
      setDrafts((prev) => {
        const next = { ...prev };
        srcList.forEach((s) => {
          if (!next[s.code]) {
            next[s.code] = {
              enabled: s.enabled,
              scheduler_mode: s.scheduler_mode || 'daily_sync',
              cron_expression: s.cron_expression,
              config_json: { ...(s.config_json || {}) },
            };
          }
        });
        return next;
      });
    } catch (err) {
      setBanner({
        type: 'err',
        text: err instanceof Error ? err.message : 'Erro ao carregar painel admin',
      });
    } finally {
      setLoading(false);
    }
  }, [dailyDraftInitialized]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  // Auto-refresh while any job is queued or running
  useEffect(() => {
    const hasActive = runs.some((r) => r.status === 'queued' || r.status === 'running');
    if (!hasActive) return;
    const interval = setInterval(() => {
      loadAll();
    }, 5000);
    return () => clearInterval(interval);
  }, [runs, loadAll]);

  const updateDraft = (code: string, patch: Partial<SourceDraft>) => {
    setDrafts((prev) => ({
      ...prev,
      [code]: {
        ...prev[code],
        ...patch,
      },
    }));
  };

  const handleSaveDailySync = async () => {
    setSavingDaily(true);
    setBanner(null);
    try {
      const updated = await api.updateDailySyncScheduler(dailyDraft);
      setDailyDraft({
        schedule: updated.schedule,
        time_zone: updated.time_zone || 'UTC',
        enabled: updated.state === 'ENABLED',
      });
      setBanner({
        type: 'ok',
        text: `Agendador diário "${updated.job_id}" atualizado no Google Cloud Scheduler (${updated.schedule} · ${updated.time_zone}).`,
      });
      await loadAll();
    } catch (err) {
      setBanner({
        type: 'err',
        text: err instanceof Error ? err.message : 'Erro ao salvar agendador diário no GCP',
      });
    } finally {
      setSavingDaily(false);
    }
  };

  const handleTriggerDailySync = async () => {
    setRunningDaily(true);
    setBanner(null);
    try {
      const job = await api.triggerDailySyncScheduler();
      setBanner({
        type: 'ok',
        text: `Job "${job.job_id}" disparado no Google Cloud Scheduler! As fontes vencidas do cron genérico iniciarão em instantes.`,
      });
      setTimeout(() => loadAll(), 3000);
    } catch (err) {
      setBanner({
        type: 'err',
        text: err instanceof Error ? err.message : 'Erro ao disparar agendador diário',
      });
    } finally {
      setRunningDaily(false);
    }
  };

  const handleSaveSource = async (code: string) => {
    const draft = drafts[code];
    if (!draft) return;
    setSavingCode(code);
    setBanner(null);
    try {
      const updated = await api.updateDataSource(code, draft);
      setSources((prev) => prev.map((s) => (s.code === code ? updated : s)));
      const modeText =
        updated.scheduler_mode === 'dedicated'
          ? `sincronizado com job dedicado "pastime-${updated.code}" no Google Cloud Scheduler.`
          : 'configurado no cron diário genérico.';
      setBanner({
        type: 'ok',
        text: `Fonte "${updated.name}" salva com sucesso — ${modeText}`,
      });
      await loadAll();
    } catch (err) {
      setBanner({
        type: 'err',
        text: err instanceof Error ? err.message : 'Erro ao salvar fonte',
      });
    } finally {
      setSavingCode(null);
    }
  };

  const handleTriggerNow = async (code: string) => {
    setTriggeringCode(code);
    setBanner(null);
    try {
      const run = await api.triggerSourceRun(code);
      if (run.status === 'queued' || run.status === 'running') {
        setBanner({
          type: 'ok',
          text: `Execução manual #${run.id} enfileirada! O worker Python iniciará em instantes.`,
        });
      } else if (run.status === 'failed') {
        setBanner({
          type: 'err',
          text: `Execução manual #${run.id} falhou: ${run.error_message || 'verifique os logs abaixo.'}`,
        });
      } else {
        setBanner({
          type: 'ok',
          text: `Execução manual #${run.id} concluída (${run.status}): ${run.items_processed} processados, +${run.items_created} criados, ~${run.items_updated} atualizados.`,
        });
      }
      loadAll();
    } catch (err) {
      setBanner({
        type: 'err',
        text: err instanceof Error ? err.message : 'Erro ao disparar job',
      });
    } finally {
      setTriggeringCode(null);
    }
  };

  const handleCancelRun = async (runId: number) => {
    setCancelingRunId(runId);
    setBanner(null);
    try {
      await api.cancelJobRun(runId);
      setBanner({
        type: 'ok',
        text: `Execução #${runId} cancelada e fonte destravada com sucesso.`,
      });
      await loadAll();
    } catch (err) {
      setBanner({
        type: 'err',
        text: err instanceof Error ? err.message : 'Erro ao cancelar execução',
      });
    } finally {
      setCancelingRunId(null);
    }
  };

  const handleToggleRole = async (target: User) => {
    const nextRole = target.role === 'admin' ? 'user' : 'admin';
    try {
      const updated = await api.updateUserRole(target.id, nextRole);
      setUsers((prev) => prev.map((u) => (u.id === target.id ? updated : u)));
      setBanner({
        type: 'ok',
        text: `Permissão de ${updated.email} alterada para "${updated.role}".`,
      });
    } catch (err) {
      setBanner({
        type: 'err',
        text: err instanceof Error ? err.message : 'Erro ao alterar permissão',
      });
    }
  };

  if (loading) {
    return <div className="h-96 rounded-2xl bg-cinema-card animate-pulse" />;
  }

  const dailyJob = scheduler?.daily_sync_job || null;
  const gcpJobCount = scheduler?.total_jobs ?? 0;
  const freeTierLimit = scheduler?.free_tier_limit ?? 3;

  return (
    <div className="space-y-8">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <div className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-emerald-300 mb-1">
            <Shield className="w-4 h-4" /> Área Exclusiva do Administrador
          </div>
          <h1 className="text-2xl font-bold text-white">Fontes de Dados &amp; Cronjobs</h1>
          <p className="text-sm text-slate-400 mt-1">
            Gerencie o agendador diário do Google Cloud Scheduler, escolha quais fontes rodam no
            cron genérico ou em scheduler próprio e acompanhe as execuções.
          </p>
        </div>
        <button
          onClick={loadAll}
          className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl bg-cinema-card border border-cinema-border text-sm text-slate-200 hover:border-amber-400/50 self-start sm:self-auto"
        >
          <RefreshCw className="w-4 h-4" /> Atualizar status
        </button>
      </div>

      {banner && (
        <div
          className={`p-4 rounded-xl border text-sm flex items-center gap-2.5 ${
            banner.type === 'ok'
              ? 'bg-emerald-500/15 border-emerald-500/35 text-emerald-200'
              : 'bg-rose-500/15 border-rose-500/35 text-rose-200'
          }`}
        >
          {banner.type === 'ok' ? (
            <CheckCircle2 className="w-4 h-4 shrink-0" />
          ) : (
            <AlertTriangle className="w-4 h-4 shrink-0" />
          )}
          <span>{banner.text}</span>
        </div>
      )}

      {/* Google Cloud Scheduler — Global Daily Sync + Monitoring Card */}
      <section className="rounded-2xl bg-cinema-card border border-indigo-400/30 p-5 space-y-4">
        <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-4">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <Cloud className="w-5 h-5 text-indigo-300" />
              <h2 className="text-lg font-bold text-white">
                Cron Diário Genérico (Google Cloud Scheduler)
              </h2>
              {dailyJob && (
                <span className="font-mono text-xs px-2 py-0.5 rounded bg-cinema-elevated text-indigo-200 border border-indigo-400/30">
                  {dailyJob.job_id}
                </span>
              )}
              {dailyJob && renderGcpJobStatusBadge(dailyJob)}
              {dailyJob && renderGcpLastResultBadge(dailyJob)}
            </div>
            <p className="text-xs text-slate-400 leading-relaxed max-w-2xl">
              Acorda o Cloud Run no horário abaixo e executa sequencialmente todas as fontes ativas
              configuradas como <strong className="text-slate-200">Cron diário (Genérico)</strong>{' '}
              que estiverem vencidas. Fontes em <strong className="text-slate-200">Scheduler próprio</strong>{' '}
              possuem um job independente no GCP.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            {scheduler?.configured && (
              <span
                className={`text-xs px-2.5 py-1.5 rounded-xl border font-medium ${
                  gcpJobCount > freeTierLimit
                    ? 'bg-rose-500/15 text-rose-200 border-rose-500/40'
                    : gcpJobCount === freeTierLimit
                      ? 'bg-amber-500/15 text-amber-200 border-amber-500/40'
                      : 'bg-cinema-elevated text-slate-200 border-cinema-border'
                }`}
                title="O Google Cloud Scheduler oferece 3 jobs gratuitos por mês"
              >
                Jobs no GCP: <strong>{gcpJobCount}</strong> / {freeTierLimit} gratuitos
              </span>
            )}
            {scheduler?.alert_email && (
              <span
                className="inline-flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-xl bg-emerald-500/10 text-emerald-200 border border-emerald-500/30"
                title="Google Cloud Monitoring envia e-mail automático em caso de erro ou timeout de job"
              >
                <BellRing className="w-3.5 h-3.5 text-emerald-400" />
                Alertas: {scheduler.alert_email}
              </span>
            )}
          </div>
        </div>

        {scheduler?.error && (
          <div className="p-3 rounded-xl bg-rose-500/15 border border-rose-500/35 text-xs text-rose-200">
            {scheduler.error}
          </div>
        )}

        {!scheduler?.configured ? (
          <div className="text-xs text-slate-400 bg-cinema-elevated/60 border border-cinema-border rounded-xl p-3">
            Integração direta com o Google Cloud Scheduler desativada neste ambiente (defina{' '}
            <code className="font-mono text-slate-200">GCP_PROJECT_ID</code> para gerenciar os jobs
            do Cloud Scheduler diretamente por aqui).
          </div>
        ) : (
          <div className="pt-3 border-t border-cinema-border flex flex-col xl:flex-row xl:items-end justify-between gap-4">
            <div className="flex flex-wrap items-end gap-3">
              <div className="space-y-1">
                <label className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                  <Clock className="w-3.5 h-3.5 text-indigo-300" />
                  Expressão Cron
                </label>
                <input
                  type="text"
                  value={dailyDraft.schedule}
                  onChange={(e) =>
                    setDailyDraft((prev) => ({ ...prev, schedule: e.target.value }))
                  }
                  className="w-36 px-3 py-1.5 rounded-xl bg-cinema-elevated border border-cinema-border font-mono text-sm text-white focus:outline-none focus:border-indigo-400"
                />
              </div>

              <div className="space-y-1">
                <label className="text-xs font-semibold text-slate-300 block">Fuso horário</label>
                <select
                  value={dailyDraft.time_zone}
                  onChange={(e) =>
                    setDailyDraft((prev) => ({ ...prev, time_zone: e.target.value }))
                  }
                  className="px-3 py-1.5 rounded-xl bg-cinema-elevated border border-cinema-border text-xs text-slate-200"
                >
                  {TIMEZONE_OPTIONS.map((tz) => (
                    <option key={tz.value} value={tz.value}>
                      {tz.label}
                    </option>
                  ))}
                </select>
              </div>

              <div className="space-y-1">
                <label className="text-xs font-semibold text-slate-300 block">Preset</label>
                <select
                  value=""
                  onChange={(e) => {
                    if (e.target.value) {
                      setDailyDraft((prev) => ({ ...prev, schedule: e.target.value }));
                    }
                  }}
                  className="px-2.5 py-1.5 rounded-xl bg-cinema-elevated border border-cinema-border text-xs text-slate-300"
                >
                  <option value="">Escolher horário...</option>
                  {CRON_PRESETS.map((p) => (
                    <option key={p.value} value={p.value}>
                      {p.label} ({p.value})
                    </option>
                  ))}
                </select>
              </div>

              <label className="inline-flex items-center gap-2 px-3 py-2 rounded-xl bg-cinema-elevated border border-cinema-border cursor-pointer text-xs font-medium">
                <input
                  type="checkbox"
                  checked={dailyDraft.enabled}
                  onChange={(e) =>
                    setDailyDraft((prev) => ({ ...prev, enabled: e.target.checked }))
                  }
                  className="accent-indigo-400 w-4 h-4"
                />
                <span>Ativo no GCP</span>
              </label>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                onClick={handleSaveDailySync}
                disabled={savingDaily}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-indigo-500 text-white font-semibold text-xs hover:bg-indigo-400 disabled:opacity-50"
              >
                <Save className="w-3.5 h-3.5" />
                {savingDaily ? 'Salvando no GCP...' : 'Salvar Cron Diário'}
              </button>
              <button
                type="button"
                onClick={handleTriggerDailySync}
                disabled={runningDaily || !dailyJob}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 font-semibold text-xs hover:bg-emerald-500/30 disabled:opacity-40"
              >
                <Play className="w-3.5 h-3.5" />
                {runningDaily ? 'Disparando...' : 'Disparar agora'}
              </button>
            </div>
          </div>
        )}

        {dailyJob && (
          <div className="text-xs text-slate-400 flex flex-wrap gap-x-6 gap-y-1 pt-2 border-t border-cinema-border/60">
            <span>
              Última execução (GCP):{' '}
              <strong className="text-slate-200">{formatDate(dailyJob.last_attempt_time)}</strong>
            </span>
            <span>
              Próxima execução (GCP):{' '}
              <strong className="text-indigo-200">{formatDate(dailyJob.schedule_time)}</strong>
            </span>
            <span>
              Timeout: <strong className="text-slate-300">{dailyJob.attempt_deadline || '900s'}</strong>
            </span>
          </div>
        )}
      </section>

      {/* Sources Grid */}
      <section className="space-y-4">
        {sources.map((src) => {
          const draft = drafts[src.code] || {
            enabled: src.enabled,
            scheduler_mode: src.scheduler_mode || 'daily_sync',
            cron_expression: src.cron_expression,
            config_json: src.config_json,
          };
          const numericKeys = Object.entries(draft.config_json || {}).filter(
            ([, val]) => typeof val === 'number'
          );
          const dedicatedJob = scheduler?.dedicated_jobs?.[src.code] || null;
          const willExceedFreeTier =
            scheduler?.configured &&
            draft.scheduler_mode === 'dedicated' &&
            src.scheduler_mode !== 'dedicated' &&
            gcpJobCount >= freeTierLimit;

          return (
            <div
              key={src.code}
              className="rounded-2xl bg-cinema-card border border-cinema-border p-5 space-y-4"
            >
              <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-4">
                <div className="space-y-1.5 max-w-2xl">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="text-lg font-bold text-white">{src.name}</h2>
                    <span className="font-mono text-xs px-2 py-0.5 rounded bg-cinema-elevated text-slate-300 border border-cinema-border">
                      {src.code}
                    </span>
                    {src.api_key_configured ? (
                      <span className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                        <KeyRound className="w-3 h-3" /> Credencial pronta
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-300 border border-amber-500/30">
                        <AlertTriangle className="w-3 h-3" /> Falta API key no .env
                      </span>
                    )}
                    {src.last_status && (
                      <span
                        className={`text-[11px] px-2 py-0.5 rounded-full border font-medium uppercase ${
                          STATUS_BADGE[src.last_status] || STATUS_BADGE.queued
                        }`}
                      >
                        {src.last_status}
                      </span>
                    )}
                    {src.scheduler_mode === 'dedicated' ? (
                      <span className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-full bg-indigo-500/15 text-indigo-200 border border-indigo-400/35 font-medium">
                        <Cloud className="w-3 h-3" /> Scheduler próprio (pastime-{src.code})
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-full bg-slate-700/40 text-slate-300 border border-slate-600/40 font-medium">
                        <Layers className="w-3 h-3" /> Cron diário genérico
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-slate-400 leading-relaxed">{src.description}</p>
                </div>

                {/* Enable toggle + Save + Run now */}
                <div className="flex flex-wrap items-center gap-2.5">
                  <label className="inline-flex items-center gap-2 px-3 py-2 rounded-xl bg-cinema-elevated border border-cinema-border cursor-pointer text-xs font-medium">
                    <input
                      type="checkbox"
                      checked={draft.enabled}
                      onChange={(e) => updateDraft(src.code, { enabled: e.target.checked })}
                      className="accent-amber-400 w-4 h-4"
                    />
                    <span>Agendamento ativo</span>
                  </label>

                  <button
                    onClick={() => handleSaveSource(src.code)}
                    disabled={savingCode === src.code}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-amber-400 text-slate-950 font-semibold text-xs hover:bg-amber-300 disabled:opacity-50"
                  >
                    <Save className="w-3.5 h-3.5" />
                    {savingCode === src.code ? 'Salvando...' : 'Salvar Cron'}
                  </button>

                  <button
                    onClick={() => handleTriggerNow(src.code)}
                    disabled={triggeringCode === src.code || !src.api_key_configured}
                    title={
                      !src.api_key_configured
                        ? 'Configure a chave de API desta fonte no .env primeiro'
                        : 'Disparar extração imediatamente'
                    }
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 font-semibold text-xs hover:bg-emerald-500/30 disabled:opacity-40"
                  >
                    <Play className="w-3.5 h-3.5" />
                    {triggeringCode === src.code ? 'Executando...' : 'Executar agora'}
                  </button>
                </div>
              </div>

              {/* Scheduler Mode + Cron + Numeric Params */}
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 pt-3 border-t border-cinema-border">
                <div className="lg:col-span-6 space-y-3">
                  {/* Scheduler Mode Selector */}
                  <div className="space-y-1.5">
                    <span className="text-xs font-semibold text-slate-300 block">
                      Modo de Agendamento
                    </span>
                    <div className="inline-flex rounded-xl bg-cinema-elevated p-1 border border-cinema-border">
                      <button
                        type="button"
                        onClick={() => updateDraft(src.code, { scheduler_mode: 'daily_sync' })}
                        className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                          draft.scheduler_mode === 'daily_sync'
                            ? 'bg-amber-400 text-slate-950 font-bold'
                            : 'text-slate-300 hover:text-white'
                        }`}
                      >
                        Cron diário (Genérico)
                      </button>
                      <button
                        type="button"
                        onClick={() => updateDraft(src.code, { scheduler_mode: 'dedicated' })}
                        className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                          draft.scheduler_mode === 'dedicated'
                            ? 'bg-indigo-500 text-white font-bold'
                            : 'text-slate-300 hover:text-white'
                        }`}
                      >
                        Scheduler próprio (GCP)
                      </button>
                    </div>
                    {willExceedFreeTier && (
                      <div className="text-[11px] text-amber-300 flex items-center gap-1">
                        <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                        Atenção: você já possui {gcpJobCount}/{freeTierLimit} jobs gratuitos no Cloud
                        Scheduler; um novo job dedicado pode exceder a camada gratuita (US$ 0,10/mês).
                      </div>
                    )}
                  </div>

                  {/* Cron Expression */}
                  <div className="space-y-1.5">
                    <label className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                      <Clock className="w-3.5 h-3.5 text-amber-400" />
                      Expressão Cron (UTC)
                    </label>
                    <div className="flex gap-2">
                      <input
                        type="text"
                        value={draft.cron_expression}
                        onChange={(e) => updateDraft(src.code, { cron_expression: e.target.value })}
                        className="w-40 px-3 py-1.5 rounded-xl bg-cinema-elevated border border-cinema-border font-mono text-sm text-white focus:outline-none focus:border-amber-400"
                      />
                      <select
                        value=""
                        onChange={(e) => {
                          if (e.target.value) {
                            updateDraft(src.code, { cron_expression: e.target.value });
                          }
                        }}
                        className="flex-1 px-2.5 py-1.5 rounded-xl bg-cinema-elevated border border-cinema-border text-xs text-slate-300"
                      >
                        <option value="">Escolher preset de frequência...</option>
                        {CRON_PRESETS.map((p) => (
                          <option key={p.value} value={p.value}>
                            {p.label} ({p.value})
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="text-[11px] text-slate-400 flex flex-wrap gap-x-4 gap-y-1">
                      <span>Última execução: {formatDate(src.last_run_at)}</span>
                      <span>
                        Próxima:{' '}
                        {formatDate(
                          dedicatedJob?.schedule_time && src.scheduler_mode === 'dedicated'
                            ? dedicatedJob.schedule_time
                            : src.next_run_at
                        )}
                      </span>
                    </div>
                    {dedicatedJob && src.scheduler_mode === 'dedicated' && (
                      <div className="flex flex-wrap items-center gap-2 pt-1 text-[11px]">
                        {renderGcpJobStatusBadge(dedicatedJob)}
                        {renderGcpLastResultBadge(dedicatedJob)}
                        <span className="text-slate-400">
                          Último disparo GCP: {formatDate(dedicatedJob.last_attempt_time)}
                        </span>
                      </div>
                    )}
                  </div>
                </div>

                {/* Config JSON numeric parameters */}
                <div className="lg:col-span-6 flex flex-wrap gap-3 items-start">
                  {numericKeys.map(([paramKey, paramVal]) => (
                    <div key={paramKey} className="space-y-1">
                      <label className="block text-[11px] font-mono text-slate-400">
                        {paramKey}
                      </label>
                      <input
                        type="number"
                        value={Number(paramVal)}
                        onChange={(e) =>
                          updateDraft(src.code, {
                            config_json: {
                              ...draft.config_json,
                              [paramKey]: Number(e.target.value),
                            },
                          })
                        }
                        className="w-28 px-2.5 py-1.5 rounded-xl bg-cinema-elevated border border-cinema-border text-sm text-white font-mono"
                      />
                    </div>
                  ))}
                </div>
              </div>
            </div>
          );
        })}
      </section>

      {/* Execution History */}
      <section className="rounded-2xl bg-cinema-card border border-cinema-border overflow-hidden">
        <div className="px-5 py-4 border-b border-cinema-border flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Terminal className="w-4 h-4 text-amber-400" />
            <h2 className="font-semibold text-base text-white">Histórico de Execuções</h2>
          </div>
          <span className="text-xs text-slate-400">Últimas {runs.length} execuções</span>
        </div>

        {runs.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-400">
            Nenhuma execução registrada ainda. Clique em "Executar agora" em qualquer fonte acima.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-cinema-elevated/60 text-slate-400 uppercase text-[11px]">
                <tr>
                  <th className="px-4 py-3">#</th>
                  <th className="px-4 py-3">Fonte</th>
                  <th className="px-4 py-3">Origem</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Processados / Criados / Atualizados</th>
                  <th className="px-4 py-3">Início</th>
                  <th className="px-4 py-3">Logs</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-cinema-border">
                {runs.map((run) => (
                  <React.Fragment key={run.id}>
                    <tr className="hover:bg-cinema-elevated/30">
                      <td className="px-4 py-3 font-mono text-slate-400">#{run.id}</td>
                      <td className="px-4 py-3 font-semibold text-white">
                        {run.source_name || run.source_code}
                      </td>
                      <td className="px-4 py-3 text-slate-300 uppercase">{run.trigger_type}</td>
                      <td className="px-4 py-3">
                        <span
                          className={`px-2 py-0.5 rounded-full border text-[11px] font-medium uppercase ${
                            STATUS_BADGE[run.status] || STATUS_BADGE.queued
                          }`}
                        >
                          {run.status}
                        </span>
                      </td>
                      <td className="px-4 py-3 font-mono text-slate-300">
                        {run.items_processed} / +{run.items_created} / ~{run.items_updated}
                      </td>
                      <td className="px-4 py-3 text-slate-400">
                        <div>{formatDate(run.started_at || run.created_at)}</div>
                        {formatDuration(run.started_at, run.finished_at) && (
                          <div className="text-[10px] text-slate-500">
                            {run.finished_at ? 'Duração: ' : 'Decorrido: '}
                            {formatDuration(run.started_at, run.finished_at)}
                          </div>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-3">
                          <button
                            onClick={() =>
                              setExpandedRunId(expandedRunId === run.id ? null : run.id)
                            }
                            className="text-amber-300 hover:underline font-medium"
                          >
                            {expandedRunId === run.id ? 'Ocultar' : 'Ver log'}
                          </button>
                          {(run.status === 'running' || run.status === 'queued') && (
                            <button
                              onClick={() => handleCancelRun(run.id)}
                              disabled={cancelingRunId === run.id}
                              className="inline-flex items-center gap-1 text-rose-300 hover:text-rose-200 hover:underline font-medium disabled:opacity-50"
                              title="Marcar execução travada como falha e destravar a fonte"
                            >
                              <XCircle className="w-3.5 h-3.5" />
                              {cancelingRunId === run.id ? 'Cancelando...' : 'Cancelar'}
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                    {expandedRunId === run.id && (
                      <tr>
                        <td colSpan={7} className="px-4 py-3 bg-slate-950/70">
                          {run.error_message && (
                            <div className="mb-2 text-rose-300 font-semibold">
                              Erro: {run.error_message}
                            </div>
                          )}
                          <pre className="text-[11px] font-mono text-slate-300 whitespace-pre-wrap max-h-60 overflow-y-auto">
                            {run.log_output || 'Sem logs registrados.'}
                          </pre>
                        </td>
                      </tr>
                    )}
                  </React.Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Users & Admin Role Management */}
      <section className="rounded-2xl bg-cinema-card border border-cinema-border overflow-hidden">
        <div className="px-5 py-4 border-b border-cinema-border flex items-center gap-2">
          <Users className="w-4 h-4 text-amber-400" />
          <h2 className="font-semibold text-base text-white">Usuários &amp; Permissões</h2>
        </div>
        <div className="divide-y divide-cinema-border">
          {users.map((u) => (
            <div key={u.id} className="px-5 py-3 flex items-center justify-between gap-4 text-sm">
              <div>
                <div className="font-medium text-white">
                  {u.name || u.email}{' '}
                  {u.id === currentUser.id && (
                    <span className="text-xs text-slate-400">(você)</span>
                  )}
                </div>
                <div className="text-xs text-slate-400">{u.email}</div>
              </div>
              <div className="flex items-center gap-3">
                <span
                  className={`text-xs px-2.5 py-0.5 rounded-full font-semibold uppercase ${
                    u.role === 'admin'
                      ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40'
                      : 'bg-slate-700/60 text-slate-300'
                  }`}
                >
                  {u.role}
                </span>
                {u.id !== currentUser.id && (
                  <button
                    onClick={() => handleToggleRole(u)}
                    className="text-xs px-2.5 py-1 rounded-lg bg-cinema-elevated border border-cinema-border text-slate-300 hover:border-amber-400/50 hover:text-white"
                  >
                    {u.role === 'admin' ? 'Remover Admin' : 'Tornar Admin'}
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
};
