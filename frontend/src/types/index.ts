export type RelevanceLevel = 'off' | 'low' | 'medium' | 'high';
export type Direction = 'desc' | 'asc';

export interface User {
  id: string;
  email: string;
  name: string | null;
  avatar_url: string | null;
  role: 'admin' | 'user';
  timezone: string;
  is_active: boolean;
  created_at: string;
}

export interface AuthStatus {
  authenticated: boolean;
  user: User | null;
  google_oauth_enabled: boolean;
  dev_auth_bypass: boolean;
}

export interface AttributeWeightConfig {
  level: RelevanceLevel;
  direction?: Direction | null;
}

export interface RankingWeights {
  imdb_rating: AttributeWeightConfig;
  rt_critics: AttributeWeightConfig;
  rt_audience: AttributeWeightConfig;
  metacritic: AttributeWeightConfig;
  letterboxd: AttributeWeightConfig;
  tmdb_rating: AttributeWeightConfig;
  trakt_rating: AttributeWeightConfig;
  votes: AttributeWeightConfig;
  awards: AttributeWeightConfig;
  release_year: AttributeWeightConfig;
  runtime_minutes: AttributeWeightConfig;
}

export interface RankingConfig {
  preset_name: string;
  weights: RankingWeights;
  min_votes_filter: number;
  streaming_providers: string[];
  updated_at?: string | null;
}

export interface RankingPreset {
  key: string;
  label: string;
  description: string;
  min_votes_filter: number;
  weights: RankingWeights;
}

export interface RecalculateResult {
  titles_ranked: number;
  duration_ms: number;
  config: RankingConfig;
}

export interface TitleRating {
  source_code: string;
  provider_code: string;
  raw_score: number;
  raw_scale: string;
  normalized_score: number;
  vote_count: number | null;
  source_url: string | null;
  fetched_at: string;
}

export interface UserTitleState {
  watched: boolean;
  watchlist: boolean;
  ignored: boolean;
  personal_rating: number | null;
  notes: string | null;
  watched_at: string | null;
}

export interface StreamingProvider {
  name: string;
  logo_url?: string | null;
  type?: string;
}

export interface BreakdownItem {
  normalized: number;
  weight: number;
  level: RelevanceLevel;
  direction?: Direction;
}

export interface TitleItem {
  id: number;
  imdb_id: string;
  tmdb_id: number | null;
  title_type: string;
  primary_title: string;
  original_title: string | null;
  pt_br_title: string | null;
  release_year: number | null;
  end_year: number | null;
  runtime_minutes: number | null;
  overview: string | null;
  poster_url: string | null;
  streaming_providers: StreamingProvider[];
  imdb_votes: number | null;
  awards_summary: string | null;
  awards_wins: number | null;
  awards_nominations: number | null;
  genres: string[];
  ratings: TitleRating[];
  user_score: number | null;
  score_delta: number | null;
  sources_matched: number;
  breakdown: Record<string, BreakdownItem>;
  user_state: UserTitleState;
}

export interface TitleListResponse {
  items: TitleItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface StreamingProviderStat {
  name: string;
  logo_url?: string | null;
  count: number;
}

export interface CatalogStats {
  total_titles: number;
  watched_count: number;
  watchlist_count: number;
  ignored_count: number;
  genres: string[];
  title_types: string[];
  streaming_providers: StreamingProviderStat[];
  user_streaming_providers: string[];
}

export interface JobRun {
  id: number;
  source_id: number;
  source_code: string | null;
  source_name: string | null;
  trigger_type: string;
  status: 'queued' | 'running' | 'success' | 'partial' | 'failed';
  items_processed: number;
  items_created: number;
  items_updated: number;
  log_output: string | null;
  error_message: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export type SchedulerMode = 'daily_sync' | 'dedicated';

export interface CloudSchedulerJob {
  job_id: string;
  schedule: string;
  time_zone: string;
  state: string;
  uri: string;
  attempt_deadline: string | null;
  last_attempt_time: string | null;
  schedule_time: string | null;
  last_status_code: number | null;
  last_status_ok: boolean | null;
  last_status_message: string | null;
}

export interface SchedulerOverview {
  configured: boolean;
  project_id: string | null;
  region: string | null;
  free_tier_limit: number;
  total_jobs: number;
  daily_sync_job: CloudSchedulerJob | null;
  dedicated_jobs: Record<string, CloudSchedulerJob>;
  alert_email: string;
  error: string | null;
}

export interface DailySyncTriggerResponse {
  mode: 'gcp' | 'local';
  job: CloudSchedulerJob | null;
  executed: Array<{
    code: string;
    run_id: number;
    status: string;
    items_processed: number;
    items_created: number;
    items_updated: number;
  }>;
  skipped: Array<{ code: string; reason: string }>;
  message: string;
}

export interface DataSource {
  id: number;
  code: string;
  name: string;
  description: string;
  provides_ratings: string[];
  enabled: boolean;
  scheduler_mode: SchedulerMode;
  cron_expression: string;
  config_json: Record<string, unknown>;
  api_key_configured: boolean;
  last_run_at: string | null;
  last_status: string | null;
  next_run_at: string | null;
  recent_runs: JobRun[];
}
