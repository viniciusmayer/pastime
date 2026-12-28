import type {
  AuthStatus,
  CatalogStats,
  CloudSchedulerJob,
  DailySyncTriggerResponse,
  DataSource,
  JobRun,
  RankingConfig,
  RankingPreset,
  RankingWeights,
  RecalculateResult,
  SchedulerMode,
  SchedulerOverview,
  TitleListResponse,
  User,
  UserTitleState,
} from '../types';

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      'X-Requested-With': 'XMLHttpRequest',
      ...(options?.headers ?? {}),
    },
    ...options,
  });

  if (!res.ok) {
    let message = `Erro HTTP ${res.status}`;
    try {
      const data = await res.json();
      if (data?.detail) {
        message = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail);
      }
    } catch {
      // ignore non-JSON body
    }
    throw new Error(message);
  }

  return res.json() as Promise<T>;
}

export const api = {
  // Auth
  getAuthStatus: () => request<AuthStatus>('/api/auth/me'),
  devLogin: (email: string, name?: string) =>
    request<User>('/api/auth/dev-login', {
      method: 'POST',
      body: JSON.stringify({ email, name }),
    }),
  logout: () => request<{ ok: boolean }>('/api/auth/logout', { method: 'POST' }),
  updateUserProfile: (payload: { timezone: string }) =>
    request<User>('/api/auth/profile', {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),

  // Catalog
  getCatalogStats: () => request<CatalogStats>('/api/catalog/stats'),
  getTitles: (
    params: Record<string, string | number | boolean | string[] | undefined>
  ) => {
    const search = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (Array.isArray(v)) {
        v.forEach((item) => {
          if (item !== undefined && item !== '') {
            search.append(k, String(item));
          }
        });
      } else if (v !== undefined && v !== '' && v !== null) {
        search.set(k, String(v));
      }
    });
    return request<TitleListResponse>(`/api/titles?${search.toString()}`);
  },
  updateTitleState: (
    titleId: number,
    state: Partial<{
      watched: boolean;
      watchlist: boolean;
      ignored: boolean;
      personal_rating: number | null;
      notes: string | null;
    }>
  ) =>
    request<UserTitleState>(`/api/titles/${titleId}/state`, {
      method: 'PUT',
      body: JSON.stringify(state),
    }),

  // Ranking
  getRankingPresets: () => request<RankingPreset[]>('/api/ranking/presets'),
  getRankingConfig: () => request<RankingConfig>('/api/ranking/config'),
  updateRankingConfig: (payload: {
    preset_name: string;
    weights: RankingWeights;
    min_votes_filter: number;
    streaming_providers?: string[];
  }) =>
    request<RecalculateResult>('/api/ranking/config', {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  updateStreamingProviders: (streaming_providers: string[]) =>
    request<RankingConfig>('/api/ranking/streaming-providers', {
      method: 'PUT',
      body: JSON.stringify({ streaming_providers }),
    }),

  // Admin: Sources, Scheduler, Jobs & Users
  getDataSources: () => request<DataSource[]>('/api/admin/sources'),
  updateDataSource: (
    code: string,
    payload: {
      enabled?: boolean;
      scheduler_mode?: SchedulerMode;
      cron_expression?: string;
      config_json?: Record<string, unknown>;
    }
  ) =>
    request<DataSource>(`/api/admin/sources/${code}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  getSchedulerOverview: () => request<SchedulerOverview>('/api/admin/scheduler'),
  updateDailySyncScheduler: (payload: {
    schedule: string;
    enabled: boolean;
  }) =>
    request<CloudSchedulerJob>('/api/admin/scheduler/daily-sync', {
      method: 'PATCH',
      body: JSON.stringify({ ...payload, time_zone: 'UTC' }),
    }),
  triggerDailySyncScheduler: () =>
    request<DailySyncTriggerResponse>('/api/admin/scheduler/daily-sync/run', { method: 'POST' }),
  triggerSourceRun: (code: string) =>
    request<JobRun>(`/api/admin/sources/${code}/run`, { method: 'POST' }),
  getJobRuns: (limit = 30) => request<JobRun[]>(`/api/admin/jobs/runs?limit=${limit}`),
  cancelJobRun: (runId: number) =>
    request<JobRun>(`/api/admin/jobs/runs/${runId}/cancel`, { method: 'POST' }),
  getUsers: () => request<User[]>('/api/admin/users'),
  updateUserRole: (userId: string, role: 'admin' | 'user') =>
    request<User>(`/api/admin/users/${userId}/role`, {
      method: 'PATCH',
      body: JSON.stringify({ role }),
    }),
};
