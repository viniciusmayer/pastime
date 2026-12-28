import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  BellRing,
  CheckCircle2,
  Clock,
  Cloud,
  Globe,
  KeyRound,
  Layers,
  Lock,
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
import type { PageKey } from '../components/Layout';
import {
  DEFAULT_TIMEZONE,
  describeUtcCronInTimeZone,
  formatDateInTimeZone,
  getTimeZoneOffsetLabel,
} from '../utils/timezone';

const DAILY_SYNC_FREQUENCY_PRESETS: { value: string; label: string; short: string }[] = [
  { value: '0 0 * * *', label: '1 vez ao dia', short: 'Diária' },
  { value: '0 0 * * 0', label: '1 vez na semana', short: 'Semanal' },
  { value: '0 0 1,15 * *', label: 'A cada 15 dias', short: 'Quinzenal' },
  { value: '0 0 1 * *', label: '1 vez no mês', short: 'Mensal' },
];

const DAILY_SYNC_PRESET_VALUES = new Set(DAILY_SYNC_FREQUENCY_PRESETS.map((p) => p.value));

const DAILY_ORCHESTRATOR_PRESETS = [
  { label: 'Diário 03:00 UTC', value: '0 3 * * *' },
  { label: 'Diário 04:00 UTC', value: '0 4 * * *' },
  { label: 'Diário 05:00 UTC', value: '0 5 * * *' },
  { label: 'Diário 06:00 UTC', value: '0 6 * * *' },
  { label: 'A cada 12 horas (UTC)', value: '0 */12 * * *' },
  { label: 'A cada 6 horas (UTC)', value: '0 */6 * * *' },
];

const DEDICATED_CRON_PRESETS = [
  { label: 'A cada hora (UTC)', value: '0 * * * *' },
  { label: 'A cada 2 horas (UTC)', value: '0 */2 * * *' },
  { label: 'A cada 6 horas (UTC)', value: '0 */6 * * *' },
  { label: 'Diário 03:00 UTC', value: '0 3 * * *' },
  { label: 'Diário 06:30 UTC', value: '30 6 * * *' },
  { label: 'Semanal (Dom 03:00 UTC)', value: '0 3 * * 0' },
  { label: 'Mensal (Dia 1, 03:00 UTC)', value: '0 3 1 * *' },
];

function normalizeDailySyncPreset(expr: string): string {
  const cleaned = (expr || '').trim();
  if (DAILY_SYNC_PRESET_VALUES.has(cleaned)) return cleaned;
  const parts = cleaned.split(/\s+/);
  if (parts.length === 5) {
    const [, , dom, , dow] = parts;
    if (dom === '1,15' && dow === '*') return '0 0 1,15 * *';
    if (dom === '1' && dow === '*') return '0 0 1 * *';
    if (dom === '*' && dow !== '*') return '0 0 * * 0';
  }
  return '0 0 * * *';
}

function getFrequencyLabel(expr: string): string {
  const canonical = normalizeDailySyncPreset(expr);
  return (
    DAILY_SYNC_FREQUENCY_PRESETS.find((p) => p.value === canonical)?.label || '1 vez ao dia'
  );
}

const STATUS_BADGE: Record<string, string> = {
  queued: 'bg-slate-600/30 text-slate-200 border-slate-500/40',
  running: 'bg-sky-500/20 text-sky-300 border-sky-400/40 animate-pulse',
  success: 'bg-emerald-500/20 text-emerald-300 border-emerald-400/40',
  partial: 'bg-amber-500/20 text-amber-300 border-amber-400/40',
  failed: 'bg-rose-500/20 text-rose-300 border-rose-400/40',
};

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

interface AdminJobsPageProps {
  currentUser: User;
  onNavigate?: (page: PageKey) => void;
}

export const AdminJobsPage: React.FC<AdminJobsPageProps> = ({ currentUser, onNavigate }) => {
  const userTimeZone = currentUser.timezone || DEFAULT_TIMEZONE;
  const formatDate = useCallback(
    (iso: string | null | undefined) => formatDateInTimeZone(iso, userTimeZone),
    [userTimeZone]
  );

  const [sources, setSources] = useState<DataSource[]>([]);
  const [scheduler, setScheduler] = useState<SchedulerOverview | null>(null);
  const [dailyDraft, setDailyDraft] = useState<{
    schedule: string;
    enabled: boolean;
  }>({ schedule: '0 3 * * *', enabled: true });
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
            enabled: schedOverview.daily_sync_job.state === 'ENABLED',
          });
          setDailyDraftInitialized(true);
        }
      }
      setDrafts((prev) => {
        const next = { ...prev };
        srcList.forEach((s) => {
          if (!next[s.code]) {
            const mode: SchedulerMode = s.scheduler_mode || 'daily_sync';
            next[s.code] = {
              enabled: s.enabled,
              scheduler_mode: mode,
              cron_expression:
                mode === 'daily_sync'
                  ? normalizeDailySyncPreset(s.cron_expression)
                  : s.cron_expression,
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
    setDrafts((prev) => {
      const current = prev[code];
      const nextMode = patch.scheduler_mode ?? current.scheduler_mode;
      let nextCron = patch.cron_expression ?? current.cron_expression;
      if (patch.scheduler_mode === 'daily_sync' && patch.cron_expression === undefined) {
        nextCron = normalizeDailySyncPreset(current.cron_expression);
      }
      return {
        ...prev,
        [code]: {
          ...current,
          ...patch,
          scheduler_mode: nextMode,
          cron_expression: nextCron,
        },
      };
    });
  };

  const handleSaveDailySync = async () => {
    setSavingDaily(true);
    setBanner(null);
    try {
      const updated = await api.updateDailySyncScheduler(dailyDraft);
      setDailyDraft({
        schedule: updated.schedule,
        enabled: updated.state === 'ENABLED',
      });
      setBanner({
        type: 'ok',
        text: `Agendador diário "${updated.job_id}" atualizado no Google Cloud Scheduler (${updated.schedule} UTC).`,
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
      const res = await api.triggerDailySyncScheduler();
      setBanner({
        type: 'ok',
        text:
          res.message ||
          'Cron diário genérico disparado! As fontes ativas iniciarão em sequência.',
      });
      if (res.mode === 'gcp') {
        setTimeout(() => loadAll(), 3000);
      } else {
        await loadAll();
      }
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
      const payload = {
        ...draft,
        cron_expression:
          draft.scheduler_mode === 'daily_sync'
            ? normalizeDailySyncPreset(draft.cron_expression)
            : draft.cron_expression.trim(),
      };
      const updated = await api.updateDataSource(code, payload);
      setSources((prev) => prev.map((s) => (s.code === code ? updated : s)));
      setDrafts((prev) => ({
        ...prev,
        [code]: {
          enabled: updated.enabled,
          scheduler_mode: updated.scheduler_mode || 'daily_sync',
          cron_expression: updated.cron_expression,
          config_json: { ...(updated.config_json || {}) },
        },
      }));
      const modeText =
        updated.scheduler_mode === 'dedicated'
          ? `sincronizado com job dedicado "pastime-${updated.code}" (UTC) no Google Cloud Scheduler.`
          : `configurado no cron diário genérico (${getFrequencyLabel(updated.cron_expression)}).`;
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
  const dailyEquivalentLabel = describeUtcCronInTimeZone(dailyDraft.schedule, userTimeZone);

  const genericSources = sources.filter((s) => (s.scheduler_mode || 'daily_sync') === 'daily_sync');
  const dedicatedSources = sources.filter((s) => s.scheduler_mode === 'dedicated');
  const activeGenericSources = genericSources.filter((s) => s.enabled);

  const renderSourceCard = (src: DataSource, orderInChain?: number) => {
    const draft = drafts[src.code] || {
      enabled: src.enabled,
      scheduler_mode: src.scheduler_mode || 'daily_sync',
      cron_expression: src.cron_expression,
      config_json: src.config_json,
    };
    const isSavedGeneric = (src.scheduler_mode || 'daily_sync') === 'daily_sync';
    const isDraftGeneric = draft.scheduler_mode === 'daily_sync';
    const numericKeys = Object.entries(draft.config_json || {}).filter(
      ([, val]) => typeof val === 'number'
    );
    const dedicatedJob = scheduler?.dedicated_jobs?.[src.code] || null;
    const willExceedFreeTier =
      scheduler?.configured &&
      draft.scheduler_mode === 'dedicated' &&
      src.scheduler_mode !== 'dedicated' &&
      gcpJobCount >= freeTierLimit;
    const dedicatedEquivalent = !isDraftGeneric
      ? describeUtcCronInTimeZone(draft.cron_expression, userTimeZone)
      : null;

    return (
      <div
        key={src.code}
        className={`relative rounded-2xl bg-cinema-card border p-5 space-y-4 transition ${
          isSavedGeneric && !src.enabled
            ? 'border-cinema-border/70 opacity-80'
            : isSavedGeneric
              ? 'border-indigo-400/25'
              : 'border-cinema-border'
        }`}
      >
        {/* Horizontal tree connector for sources under the Generic Daily Cron */}
        {isSavedGeneric && (
          <>
            <span
              aria-hidden="true"
              className="hidden sm:block absolute -left-6 top-8 w-6 h-0.5 bg-indigo-400/40"
            />
            <span
              aria-hidden="true"
              className={`hidden sm:block absolute -left-[29px] top-[27px] w-2.5 h-2.5 rounded-full border-2 border-cinema-bg ${
                src.enabled ? 'bg-indigo-400' : 'bg-slate-600'
              }`}
            />
          </>
        )}

        <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-4">
          <div className="space-y-1.5 max-w-2xl">
            <div className="flex flex-wrap items-center gap-2">
              {orderInChain !== undefined && (
                <span
                  className={`font-mono text-[11px] font-bold px-2 py-0.5 rounded-md border ${
                    src.enabled
                      ? 'bg-indigo-500/20 text-indigo-200 border-indigo-400/40'
                      : 'bg-slate-800 text-slate-400 border-slate-700'
                  }`}
                  title="Ordem de execução no encadeamento do Cron Diário Genérico"
                >
                  #{orderInChain}
                </span>
              )}
              <h3 className="text-lg font-bold text-white">{src.name}</h3>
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
              ) : src.enabled ? (
                <span className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-full bg-indigo-500/10 text-indigo-200 border border-indigo-400/30 font-medium">
                  <Layers className="w-3 h-3" /> {getFrequencyLabel(src.cron_expression)}
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-full bg-slate-800/80 text-slate-400 border border-slate-700 font-medium">
                  Inativa no encadeamento
                </span>
              )}
            </div>
            <p className="text-xs text-slate-400 leading-relaxed">{src.description}</p>
          </div>

          {/* Enable toggle + Save + Run now */}
          <div className="flex flex-wrap items-center gap-2.5 shrink-0">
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

        {/* Scheduler Mode + Frequency/Cron + Numeric Params */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 pt-3 border-t border-cinema-border">
          <div className="lg:col-span-7 space-y-3">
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
                    isDraftGeneric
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
                    !isDraftGeneric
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
              {draft.scheduler_mode !== (src.scheduler_mode || 'daily_sync') && (
                <div className="text-[11px] text-sky-300">
                  Clique em <strong>Salvar Cron</strong> para mover esta fonte para{' '}
                  {isDraftGeneric ? 'o Cron Diário Genérico' : 'Schedulers Independentes'}.
                </div>
              )}
            </div>

            {isDraftGeneric ? (
              /* Generic Daily Sync: Frequency Preset + Read-only Cron */
              <div className="space-y-2">
                <label className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                  <Clock className="w-3.5 h-3.5 text-amber-400" />
                  Frequência no Cron Diário Genérico
                </label>

                <div className="flex flex-wrap items-center gap-2">
                  <div className="inline-flex flex-wrap rounded-xl bg-cinema-elevated p-1 border border-cinema-border gap-1">
                    {DAILY_SYNC_FREQUENCY_PRESETS.map((preset) => {
                      const active =
                        normalizeDailySyncPreset(draft.cron_expression) === preset.value;
                      return (
                        <button
                          key={preset.value}
                          type="button"
                          onClick={() => updateDraft(src.code, { cron_expression: preset.value })}
                          className={`px-2.5 py-1.5 rounded-lg text-xs font-medium transition ${
                            active
                              ? 'bg-indigo-500 text-white font-semibold shadow'
                              : 'text-slate-300 hover:text-white'
                          }`}
                        >
                          {preset.label}
                        </button>
                      );
                    })}
                  </div>

                  <div
                    className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl bg-slate-900/70 border border-cinema-border/80 text-slate-400"
                    title="Expressão UTC controlada automaticamente pela frequência selecionada"
                  >
                    <Lock className="w-3 h-3 text-slate-500 shrink-0" />
                    <input
                      type="text"
                      readOnly
                      value={normalizeDailySyncPreset(draft.cron_expression)}
                      aria-label={`Expressão cron somente leitura de ${src.name}`}
                      className="w-24 bg-transparent font-mono text-xs text-slate-300 focus:outline-none cursor-default"
                    />
                    <span className="text-[10px] uppercase tracking-wider text-slate-500">
                      UTC
                    </span>
                  </div>
                </div>

                <p className="text-[11px] text-slate-400">
                  O horário exato de disparo é controlado pelo{' '}
                  <strong className="text-slate-300">Cron Diário Genérico</strong> acima; a
                  aplicação encadeia esta fonte automaticamente conforme a frequência escolhida.
                </p>

                <div className="text-[11px] text-slate-400 flex flex-wrap gap-x-4 gap-y-1">
                  <span>
                    Última execução:{' '}
                    <strong className="text-slate-200">{formatDate(src.last_run_at)}</strong>
                  </span>
                  <span>
                    Próxima elegibilidade:{' '}
                    <strong className="text-slate-200">{formatDate(src.next_run_at)}</strong>
                  </span>
                </div>
              </div>
            ) : (
              /* Dedicated Scheduler: Editable UTC Cron + Presets + Local TZ Preview */
              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                  <Clock className="w-3.5 h-3.5 text-indigo-300" />
                  Expressão Cron (UTC)
                </label>
                <div className="flex flex-wrap gap-2">
                  <input
                    type="text"
                    value={draft.cron_expression}
                    onChange={(e) => updateDraft(src.code, { cron_expression: e.target.value })}
                    className="w-36 px-3 py-1.5 rounded-xl bg-cinema-elevated border border-cinema-border font-mono text-sm text-white focus:outline-none focus:border-indigo-400"
                  />
                  <select
                    value=""
                    onChange={(e) => {
                      if (e.target.value) {
                        updateDraft(src.code, { cron_expression: e.target.value });
                      }
                    }}
                    className="flex-1 min-w-[180px] px-2.5 py-1.5 rounded-xl bg-cinema-elevated border border-cinema-border text-xs text-slate-300"
                  >
                    <option value="">Escolher preset (UTC)...</option>
                    {DEDICATED_CRON_PRESETS.map((p) => (
                      <option key={p.value} value={p.value}>
                        {p.label} ({p.value})
                      </option>
                    ))}
                  </select>
                </div>

                {dedicatedEquivalent && (
                  <div className="text-[11px] text-sky-300 flex items-center gap-1.5">
                    <Globe className="w-3.5 h-3.5 shrink-0" />
                    <span>Equivalente no seu fuso: {dedicatedEquivalent}</span>
                  </div>
                )}

                <div className="text-[11px] text-slate-400 flex flex-wrap gap-x-4 gap-y-1">
                  <span>
                    Última execução:{' '}
                    <strong className="text-slate-200">{formatDate(src.last_run_at)}</strong>
                  </span>
                  <span>
                    Próxima execução:{' '}
                    <strong className="text-indigo-200">
                      {formatDate(
                        dedicatedJob?.schedule_time && src.scheduler_mode === 'dedicated'
                          ? dedicatedJob.schedule_time
                          : src.next_run_at
                      )}
                    </strong>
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
            )}
          </div>

          {/* Config JSON numeric parameters */}
          <div className="lg:col-span-5 flex flex-wrap gap-3 items-start">
            {numericKeys.map(([paramKey, paramVal]) => (
              <div key={paramKey} className="space-y-1">
                <label className="block text-[11px] font-mono text-slate-400">{paramKey}</label>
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
  };

  return (
    <div className="space-y-8">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <div className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-emerald-300 mb-1">
            <Shield className="w-4 h-4" /> Área Exclusiva do Administrador
          </div>
          <h1 className="text-2xl font-bold text-white">Fontes de Dados &amp; Cronjobs</h1>
          <p className="text-sm text-slate-400 mt-1">
            Todos os agendamentos rodam em <strong className="text-slate-200">UTC</strong>. As
            fontes encadeadas abaixo do Cron Diário Genérico são executadas em sequência pela
            aplicação.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5 self-start sm:self-auto">
          <button
            type="button"
            onClick={() => onNavigate?.('ranking')}
            title="Alterar fuso horário de exibição em Meus Critérios"
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-sky-500/10 border border-sky-400/30 text-xs text-sky-200 hover:bg-sky-500/20 transition"
          >
            <Globe className="w-3.5 h-3.5 text-sky-300" />
            <span>Exibindo em {getTimeZoneOffsetLabel(userTimeZone)}</span>
          </button>

          <button
            onClick={loadAll}
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl bg-cinema-card border border-cinema-border text-sm text-slate-200 hover:border-amber-400/50"
          >
            <RefreshCw className="w-4 h-4" /> Atualizar status
          </button>
        </div>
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

      {/* BLOCO 1: Cron Diário Genérico (Orquestrador) + Fontes Encadeadas (Árvore Indentada) */}
      <section className="space-y-0">
        <div className="rounded-2xl bg-cinema-card border border-indigo-400/40 p-5 space-y-4 shadow-lg shadow-indigo-950/20">
          <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-4">
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center gap-2">
                <Cloud className="w-5 h-5 text-indigo-300" />
                <h2 className="text-lg font-bold text-white">
                  Cron Diário Genérico{' '}
                  <span className="text-indigo-300 font-medium text-sm">
                    ({scheduler?.configured ? 'Google Cloud Scheduler · UTC' : 'Modo Local'})
                  </span>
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
                Orquestrador principal em <strong className="text-slate-200">UTC</strong>: acorda a
                aplicação no horário configurado e executa sequencialmente todas as fontes ativas
                vinculadas abaixo cuja frequência estiver vencida.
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

          {/* Pipeline Chaining Summary Strip */}
          <div className="rounded-xl bg-cinema-elevated/70 border border-indigo-400/20 px-3.5 py-2.5 flex flex-wrap items-center gap-2 text-xs">
            <span className="inline-flex items-center gap-1.5 text-indigo-200 font-semibold mr-1">
              <Layers className="w-3.5 h-3.5 text-indigo-300" />
              Encadeamento ({activeGenericSources.length} ativa(s) de {genericSources.length}):
            </span>
            {genericSources.length === 0 ? (
              <span className="text-slate-400">Nenhuma fonte vinculada ao cron genérico.</span>
            ) : (
              genericSources.map((src, idx) => (
                <React.Fragment key={src.code}>
                  {idx > 0 && <ArrowRight className="w-3.5 h-3.5 text-slate-500 shrink-0" />}
                  <span
                    className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-lg border font-medium ${
                      src.enabled
                        ? 'bg-indigo-500/15 text-indigo-100 border-indigo-400/35'
                        : 'bg-slate-800/70 text-slate-400 border-slate-700 line-through'
                    }`}
                    title={
                      src.enabled
                        ? `${src.name} — ${getFrequencyLabel(src.cron_expression)}`
                        : `${src.name} — inativa (será ignorada no encadeamento)`
                    }
                  >
                    <span className="font-mono text-[10px] opacity-75">#{idx + 1}</span>
                    {src.code.toUpperCase()}
                  </span>
                </React.Fragment>
              ))
            )}
          </div>

          {scheduler?.error && (
            <div className="p-3 rounded-xl bg-rose-500/15 border border-rose-500/35 text-xs text-rose-200">
              {scheduler.error}
            </div>
          )}

          {!scheduler?.configured ? (
            <div className="pt-3 border-t border-cinema-border flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div className="text-xs text-slate-400">
                Ambiente local (sem <code className="font-mono text-slate-200">GCP_PROJECT_ID</code>
                ): ative abaixo as fontes que deseja executar e clique em{' '}
                <strong className="text-slate-200">Disparar cron genérico agora</strong> para
                executar o encadeamento manualmente.
              </div>
              <button
                type="button"
                onClick={handleTriggerDailySync}
                disabled={runningDaily || activeGenericSources.length === 0}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 font-semibold text-xs hover:bg-emerald-500/30 disabled:opacity-40 shrink-0 self-start sm:self-auto"
              >
                <Play className="w-3.5 h-3.5" />
                {runningDaily ? 'Executando encadeamento...' : 'Disparar cron genérico agora'}
              </button>
            </div>
          ) : (
            <div className="pt-3 border-t border-cinema-border space-y-3">
              <div className="flex flex-col xl:flex-row xl:items-end justify-between gap-4">
                <div className="flex flex-wrap items-end gap-3">
                  <div className="space-y-1">
                    <label className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                      <Clock className="w-3.5 h-3.5 text-indigo-300" />
                      Expressão Cron (UTC)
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
                    <label className="text-xs font-semibold text-slate-300 block">
                      Preset (UTC)
                    </label>
                    <select
                      value=""
                      onChange={(e) => {
                        if (e.target.value) {
                          setDailyDraft((prev) => ({ ...prev, schedule: e.target.value }));
                        }
                      }}
                      className="px-2.5 py-1.5 rounded-xl bg-cinema-elevated border border-cinema-border text-xs text-slate-300"
                    >
                      <option value="">Escolher horário UTC...</option>
                      {DAILY_ORCHESTRATOR_PRESETS.map((p) => (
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

              {dailyEquivalentLabel && (
                <div className="text-xs text-sky-300 flex items-center gap-1.5">
                  <Globe className="w-3.5 h-3.5 shrink-0" />
                  <span>Equivalente no seu fuso: {dailyEquivalentLabel}</span>
                </div>
              )}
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
                Timeout:{' '}
                <strong className="text-slate-300">{dailyJob.attempt_deadline || '900s'}</strong>
              </span>
              <span>
                Fuso no GCP: <strong className="text-slate-300">{dailyJob.time_zone}</strong>
              </span>
            </div>
          )}
        </div>

        {/* Indented Tree of Generic Daily Sync Child Sources */}
        {genericSources.length > 0 && (
          <div className="relative ml-2 sm:ml-7 pl-3 sm:pl-6 border-l-2 border-indigo-400/35 pt-4 space-y-4">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-indigo-300/90 flex items-center gap-1.5">
              <Layers className="w-3.5 h-3.5" />
              Fontes executadas pelo Cron Diário Genérico ({genericSources.length})
            </div>
            {genericSources.map((src, idx) => renderSourceCard(src, idx + 1))}
          </div>
        )}
      </section>

      {/* BLOCO 2: Schedulers Independentes (Root Level — No Indentation) */}
      <section className="space-y-4 pt-2 border-t border-cinema-border/60">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div>
            <h2 className="text-lg font-bold text-white flex items-center gap-2">
              <Cloud className="w-5 h-5 text-amber-400" />
              Schedulers Independentes
              <span className="text-xs font-semibold px-2 py-0.5 rounded-full bg-cinema-elevated border border-cinema-border text-slate-300">
                {dedicatedSources.length}
              </span>
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              Fontes com job próprio no Google Cloud Scheduler (em UTC), executadas fora do
              encadeamento do Cron Diário Genérico.
            </p>
          </div>
        </div>

        {dedicatedSources.length === 0 ? (
          <div className="rounded-2xl bg-cinema-card/60 border border-dashed border-cinema-border p-5 text-xs text-slate-400">
            Nenhuma fonte configurada com scheduler próprio no momento. Para destacar uma fonte,
            altere o <strong>Modo de Agendamento</strong> dela para{' '}
            <strong>Scheduler próprio (GCP)</strong> e salve.
          </div>
        ) : (
          <div className="space-y-4">
            {dedicatedSources.map((src) => renderSourceCard(src))}
          </div>
        )}
      </section>

      {/* Execution History */}
      <section className="rounded-2xl bg-cinema-card border border-cinema-border overflow-hidden">
        <div className="px-5 py-4 border-b border-cinema-border flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Terminal className="w-4 h-4 text-amber-400" />
            <h2 className="font-semibold text-base text-white">Histórico de Execuções</h2>
          </div>
          <span className="text-xs text-slate-400">
            Últimas {runs.length} execuções · {userTimeZone}
          </span>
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
                <div className="text-xs text-slate-400">
                  {u.email} · <span className="text-slate-500">{u.timezone || DEFAULT_TIMEZONE}</span>
                </div>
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
