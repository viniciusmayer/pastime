import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowRight, Check, CheckCircle2, Globe, RefreshCw, Save, Search, Tv } from 'lucide-react';
import { api } from '../api/client';
import type {
  Direction,
  RankingWeights,
  RecalculateResult,
  RelevanceLevel,
  StreamingProviderStat,
  User,
} from '../types';
import type { PageKey } from '../components/Layout';
import {
  COMMON_TIMEZONES,
  DEFAULT_TIMEZONE,
  formatCurrentClockInTimeZone,
  getBrowserTimeZone,
} from '../utils/timezone';

const LEVELS: { value: RelevanceLevel; label: string; badge: string }[] = [
  { value: 'off', label: 'Desativado', badge: '0x' },
  { value: 'low', label: 'Baixo', badge: '1x' },
  { value: 'medium', label: 'Médio', badge: '2x' },
  { value: 'high', label: 'Alto', badge: '3x' },
];

const RATING_ROWS: {
  key: keyof RankingWeights;
  title: string;
  subtitle: string;
  accent: string;
}[] = [
  {
    key: 'imdb_rating',
    title: 'IMDb',
    subtitle: 'Nota do público geral mundial (0–10)',
    accent: 'text-amber-300',
  },
  {
    key: 'rt_critics',
    title: 'Rotten Tomatoes — Críticos',
    subtitle: 'Consenso da crítica especializada (Tomatometer %)',
    accent: 'text-red-300',
  },
  {
    key: 'rt_audience',
    title: 'Rotten Tomatoes — Audiência',
    subtitle: 'Aprovação do público no Rotten Tomatoes (%)',
    accent: 'text-orange-300',
  },
  {
    key: 'metacritic',
    title: 'Metacritic (Metascore)',
    subtitle: 'Média ponderada rigorosa da crítica (0–100)',
    accent: 'text-lime-300',
  },
  {
    key: 'letterboxd',
    title: 'Letterboxd',
    subtitle: 'Comunidade cinéfila (0.5–5.0 estrelas)',
    accent: 'text-emerald-300',
  },
  {
    key: 'tmdb_rating',
    title: 'TMDb',
    subtitle: 'Nota da comunidade The Movie Database (0–10)',
    accent: 'text-sky-300',
  },
  {
    key: 'trakt_rating',
    title: 'Trakt',
    subtitle: 'Avaliação da comunidade de filmes e séries (0–10)',
    accent: 'text-rose-300',
  },
];

const METADATA_ROWS: {
  key: 'release_year' | 'votes' | 'awards' | 'runtime_minutes';
  title: string;
  subtitle: string;
  ascLabel: string;
  descLabel: string;
}[] = [
  {
    key: 'release_year',
    title: 'Ano de Lançamento',
    subtitle: 'Define se clássicos antigos ou lançamentos recentes sobem no seu ranking',
    ascLabel: 'Mais antigo é melhor',
    descLabel: 'Mais recente é melhor',
  },
  {
    key: 'votes',
    title: 'Volume de Votos (escala log)',
    subtitle: 'Prioriza títulos amplamente validados ou joias menos conhecidas',
    descLabel: 'Mais votos é melhor',
    ascLabel: 'Menos votos (hidden gems)',
  },
  {
    key: 'awards',
    title: 'Premiações e Indicações (escala log)',
    subtitle: 'Prioriza títulos premiados e indicados (Oscars, Emmys, festivais via OMDb)',
    descLabel: 'Mais premiados é melhor',
    ascLabel: 'Menos premiados',
  },
  {
    key: 'runtime_minutes',
    title: 'Duração (minutos)',
    subtitle: 'Útil caso prefira filmes mais enxutos ou épicos mais longos',
    ascLabel: 'Mais curto é melhor',
    descLabel: 'Mais longo é melhor',
  },
];

const StreamingPlatformTile: React.FC<{
  provider: StreamingProviderStat;
  active: boolean;
  onToggle: () => void;
}> = ({ provider, active, onToggle }) => {
  const nameRef = useRef<HTMLSpanElement | null>(null);
  const [showTruncatedTooltip, setShowTruncatedTooltip] = useState(false);

  const handleMouseEnter = () => {
    const el = nameRef.current;
    if (el && el.scrollWidth > el.clientWidth) {
      setShowTruncatedTooltip(true);
    }
  };

  return (
    <div
      className="relative"
      onMouseEnter={handleMouseEnter}
      onMouseLeave={() => setShowTruncatedTooltip(false)}
    >
      {showTruncatedTooltip && (
        <div
          role="tooltip"
          className="pointer-events-none absolute -top-9 left-1/2 -translate-x-1/2 z-30 whitespace-nowrap rounded-lg bg-slate-950 border border-indigo-400/50 px-2.5 py-1 text-xs font-medium text-white shadow-xl shadow-black/70"
        >
          {provider.name}
        </div>
      )}
      <button
        type="button"
        title={provider.name}
        onClick={onToggle}
        className={`w-full flex items-center justify-between gap-2 px-3.5 py-2.5 rounded-xl border text-left transition ${
          active
            ? 'bg-indigo-500/20 border-indigo-400/60 text-white'
            : 'bg-cinema-elevated border-cinema-border text-slate-300 hover:border-slate-500'
        }`}
      >
        <span className="flex items-center gap-2.5 min-w-0">
          {provider.logo_url ? (
            <img
              src={provider.logo_url}
              alt={provider.name}
              className="w-5 h-5 rounded object-cover shrink-0"
            />
          ) : (
            <Tv className="w-4 h-4 text-slate-400 shrink-0" />
          )}
          <span ref={nameRef} className="text-xs font-medium truncate">
            {provider.name}
          </span>
        </span>
        <span className="flex items-center gap-1.5 shrink-0">
          {provider.count > 0 && (
            <span className="text-[11px] font-mono text-slate-400">{provider.count}</span>
          )}
          <span
            className={`w-4 h-4 rounded flex items-center justify-center border ${
              active ? 'bg-indigo-400 border-indigo-400 text-slate-950' : 'border-slate-500'
            }`}
          >
            {active && <Check className="w-3 h-3 stroke-[3]" />}
          </span>
        </span>
      </button>
    </div>
  );
};

interface RankingConfigPageProps {
  user: User;
  onUserUpdated: (user: User) => void;
  onNavigate: (page: PageKey) => void;
}

export const RankingConfigPage: React.FC<RankingConfigPageProps> = ({
  user,
  onUserUpdated,
  onNavigate,
}) => {
  const [weights, setWeights] = useState<RankingWeights | null>(null);
  const [minVotes, setMinVotes] = useState(1000);
  const [myProviders, setMyProviders] = useState<string[]>([]);
  const [availableProviders, setAvailableProviders] = useState<StreamingProviderStat[]>([]);
  const [providerQuery, setProviderQuery] = useState('');
  const [savingProviders, setSavingProviders] = useState(false);
  const [providersSavedMsg, setProvidersSavedMsg] = useState<string | null>(null);
  const [timezone, setTimezone] = useState(user.timezone || DEFAULT_TIMEZONE);
  const [savingTimezone, setSavingTimezone] = useState(false);
  const [timezoneSavedMsg, setTimezoneSavedMsg] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [result, setResult] = useState<RecalculateResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setTimezone(user.timezone || DEFAULT_TIMEZONE);
  }, [user.timezone]);

  const timezoneOptions = useMemo(() => {
    const browserTz = getBrowserTimeZone();
    const list = [...COMMON_TIMEZONES];
    const ensureIncluded = (tz: string, suffix?: string) => {
      if (tz && !list.some((item) => item.value === tz)) {
        list.unshift({ value: tz, label: suffix ? `${tz} (${suffix})` : tz });
      }
    };
    ensureIncluded(browserTz, 'navegador');
    ensureIncluded(timezone);
    return list;
  }, [timezone]);

  const handleSaveTimezone = async () => {
    setSavingTimezone(true);
    setError(null);
    setTimezoneSavedMsg(null);
    try {
      const updatedUser = await api.updateUserProfile({ timezone });
      onUserUpdated(updatedUser);
      setTimezone(updatedUser.timezone || DEFAULT_TIMEZONE);
      setTimezoneSavedMsg(`Fuso horário atualizado para ${updatedUser.timezone}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao salvar fuso horário');
    } finally {
      setSavingTimezone(false);
    }
  };

  useEffect(() => {
    Promise.all([api.getRankingConfig(), api.getCatalogStats()])
      .then(([cfg, catalogStats]) => {
        setWeights(cfg.weights);
        setMinVotes(cfg.min_votes_filter);
        setMyProviders(cfg.streaming_providers || []);
        setAvailableProviders(catalogStats.streaming_providers || []);
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Erro ao carregar configurações'))
      .finally(() => setLoading(false));
  }, []);

  const mergedProviders = useMemo(() => {
    const map = new Map<string, StreamingProviderStat>();
    availableProviders.forEach((p) => map.set(p.name, p));
    myProviders.forEach((name) => {
      if (!map.has(name)) {
        map.set(name, { name, logo_url: null, count: 0 });
      }
    });
    const list = Array.from(map.values());
    const q = providerQuery.trim().toLowerCase();
    if (!q) return list;
    return list.filter((p) => p.name.toLowerCase().includes(q));
  }, [availableProviders, myProviders, providerQuery]);

  const toggleMyProvider = (name: string) => {
    setProvidersSavedMsg(null);
    setMyProviders((prev) =>
      prev.includes(name) ? prev.filter((p) => p !== name) : [...prev, name]
    );
  };

  const handleSaveProvidersOnly = async () => {
    setSavingProviders(true);
    setError(null);
    setProvidersSavedMsg(null);
    try {
      const updated = await api.updateStreamingProviders(myProviders);
      setMyProviders(updated.streaming_providers || []);
      setProvidersSavedMsg(
        updated.streaming_providers.length > 0
          ? `${updated.streaming_providers.length} plataforma(s) salva(s) com sucesso.`
          : 'Lista de plataformas limpa com sucesso.'
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao salvar plataformas');
    } finally {
      setSavingProviders(false);
    }
  };

  const setLevel = (key: keyof RankingWeights, level: RelevanceLevel) => {
    if (!weights) return;
    setWeights({
      ...weights,
      [key]: { ...weights[key], level },
    });
  };

  const setDirection = (
    key: 'release_year' | 'votes' | 'awards' | 'runtime_minutes',
    direction: Direction
  ) => {
    if (!weights) return;
    setWeights({
      ...weights,
      [key]: { ...weights[key], direction },
    });
  };

  const handleSave = async () => {
    if (!weights) return;
    setSaving(true);
    setError(null);
    setResult(null);
    try {
      const res = await api.updateRankingConfig({
        preset_name: 'custom',
        weights,
        min_votes_filter: minVotes,
        streaming_providers: myProviders,
      });
      setResult(res);
      setMyProviders(res.config.streaming_providers || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao recalcular ranking');
    } finally {
      setSaving(false);
    }
  };

  if (loading || !weights) {
    return (
      <div className="space-y-4">
        <div className="h-24 rounded-2xl bg-cinema-card animate-pulse" />
        <div className="h-96 rounded-2xl bg-cinema-card animate-pulse" />
      </div>
    );
  }

  return (
    <div className="space-y-6 max-w-5xl mx-auto">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white">Meus Critérios de Ranking</h1>
          <p className="text-sm text-slate-400 mt-1">
            Essas configurações são exclusivas da sua conta. Ao salvar, toda a sua lista de
            sugestões é recalculada instantaneamente.
          </p>
        </div>

        <button
          onClick={handleSave}
          disabled={saving}
          className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl bg-amber-400 text-slate-950 font-bold text-sm hover:bg-amber-300 disabled:opacity-50 shadow-lg shadow-amber-500/20"
        >
          <RefreshCw className={`w-4 h-4 ${saving ? 'animate-spin' : ''}`} />
          {saving ? 'Recalculando...' : 'Salvar e Recalcular Ranking'}
        </button>
      </div>

      {result && (
        <div className="rounded-2xl bg-emerald-500/15 border border-emerald-500/35 p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 text-emerald-200 text-sm">
            <CheckCircle2 className="w-5 h-5 text-emerald-400 shrink-0" />
            <span>
              Ranking recalculado com sucesso!{' '}
              <strong>{result.titles_ranked.toLocaleString('pt-BR')}</strong> título(s) avaliados em{' '}
              <strong>{result.duration_ms} ms</strong>.
            </span>
          </div>
          <button
            onClick={() => onNavigate('watchlist')}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-emerald-400 text-slate-950 text-xs font-bold hover:bg-emerald-300 self-start sm:self-auto"
          >
            Ver minha nova lista <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {error && (
        <div className="p-4 rounded-xl bg-rose-500/15 border border-rose-500/30 text-sm text-rose-300">
          {error}
        </div>
      )}

      {/* Rating Sources Weights */}
      <section className="rounded-2xl bg-cinema-card border border-cinema-border overflow-hidden">
        <div className="px-5 py-4 border-b border-cinema-border bg-cinema-elevated/40">
          <h2 className="font-semibold text-base text-white">Relevância por Fonte de Avaliação</h2>
          <p className="text-xs text-slate-400 mt-0.5">
            Se um título não possuir nota em alguma fonte (ex.: série sem Letterboxd), a fórmula
            redistribui o peso automaticamente entre as fontes disponíveis sem penalizar o título.
          </p>
        </div>
        <div className="divide-y divide-cinema-border">
          {RATING_ROWS.map((row) => {
            const current = weights[row.key]?.level || 'off';
            return (
              <div
                key={row.key}
                className="px-5 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
              >
                <div>
                  <div className={`font-semibold text-sm ${row.accent}`}>{row.title}</div>
                  <div className="text-xs text-slate-400">{row.subtitle}</div>
                </div>
                <div className="inline-flex rounded-xl bg-cinema-elevated p-1 border border-cinema-border self-start sm:self-auto">
                  {LEVELS.map((lvl) => (
                    <button
                      key={lvl.value}
                      type="button"
                      onClick={() => setLevel(row.key, lvl.value)}
                      className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                        current === lvl.value
                          ? 'bg-amber-400 text-slate-950 font-bold shadow'
                          : 'text-slate-300 hover:text-white'
                      }`}
                    >
                      {lvl.label}
                    </button>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* Metadata Attributes with Direction */}
      <section className="rounded-2xl bg-cinema-card border border-cinema-border overflow-hidden">
        <div className="px-5 py-4 border-b border-cinema-border bg-cinema-elevated/40">
          <h2 className="font-semibold text-base text-white">Atributos de Metadados e Direção</h2>
          <p className="text-xs text-slate-400 mt-0.5">
            Configure tanto o peso quanto a direção de preferência (ex.: mais antigo é melhor, mais
            votos é melhor).
          </p>
        </div>
        <div className="divide-y divide-cinema-border">
          {METADATA_ROWS.map((row) => {
            const cfg = weights[row.key];
            const currentLevel = cfg?.level || 'off';
            const currentDir: Direction = cfg?.direction || 'desc';
            return (
              <div
                key={row.key}
                className="px-5 py-4 flex flex-col lg:flex-row lg:items-center justify-between gap-4"
              >
                <div className="max-w-md">
                  <div className="font-semibold text-sm text-white">{row.title}</div>
                  <div className="text-xs text-slate-400">{row.subtitle}</div>
                </div>

                <div className="flex flex-wrap items-center gap-3">
                  {/* Direction toggle */}
                  <div
                    className={`inline-flex rounded-xl bg-cinema-elevated p-1 border border-cinema-border ${
                      currentLevel === 'off' ? 'opacity-40 pointer-events-none' : ''
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => setDirection(row.key, 'asc')}
                      className={`px-2.5 py-1.5 rounded-lg text-xs font-medium transition ${
                        currentDir === 'asc'
                          ? 'bg-sky-400/25 text-sky-200 border border-sky-400/40 font-semibold'
                          : 'text-slate-400 hover:text-white'
                      }`}
                    >
                      {row.ascLabel}
                    </button>
                    <button
                      type="button"
                      onClick={() => setDirection(row.key, 'desc')}
                      className={`px-2.5 py-1.5 rounded-lg text-xs font-medium transition ${
                        currentDir === 'desc'
                          ? 'bg-sky-400/25 text-sky-200 border border-sky-400/40 font-semibold'
                          : 'text-slate-400 hover:text-white'
                      }`}
                    >
                      {row.descLabel}
                    </button>
                  </div>

                  {/* Level selector */}
                  <div className="inline-flex rounded-xl bg-cinema-elevated p-1 border border-cinema-border">
                    {LEVELS.map((lvl) => (
                      <button
                        key={lvl.value}
                        type="button"
                        onClick={() => setLevel(row.key, lvl.value)}
                        className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                          currentLevel === lvl.value
                            ? 'bg-amber-400 text-slate-950 font-bold shadow'
                            : 'text-slate-300 hover:text-white'
                        }`}
                      >
                        {lvl.label}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* Cutoff Filter */}
      <section className="rounded-2xl bg-cinema-card border border-cinema-border p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h2 className="font-semibold text-sm text-white">Filtro Mínimo de Votos no IMDb</h2>
          <p className="text-xs text-slate-400 mt-0.5">
            Títulos com menos votos que este valor ficam fora do seu ranking personalizado.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {[1000, 5000, 10000, 50000].map((v) => (
            <button
              key={v}
              type="button"
              onClick={() => setMinVotes(v)}
              className={`px-2.5 py-1.5 rounded-lg text-xs font-medium border ${
                minVotes === v
                  ? 'bg-amber-400/20 text-amber-300 border-amber-400/40'
                  : 'bg-cinema-elevated text-slate-300 border-cinema-border'
              }`}
            >
              {(v / 1000).toFixed(0)}k+
            </button>
          ))}
          <input
            type="number"
            min={0}
            value={minVotes}
            onChange={(e) => setMinVotes(Math.max(0, Number(e.target.value)))}
            className="w-24 px-3 py-1.5 rounded-lg bg-cinema-elevated border border-cinema-border text-sm text-white font-mono"
          />
        </div>
      </section>

      {/* My Streaming Platforms */}
      <section className="rounded-2xl bg-cinema-card border border-cinema-border">
        <div className="px-5 py-4 rounded-t-2xl border-b border-cinema-border bg-cinema-elevated/40 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <h2 className="font-semibold text-base text-white flex items-center gap-2">
              <Tv className="w-4 h-4 text-indigo-300" />
              Minhas Plataformas de Streaming (Onde eu tenho acesso)
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              Selecione os serviços que você assina para usar o atalho{' '}
              <strong className="text-slate-200">"Nas que eu tenho acesso"</strong> no filtro da tela{' '}
              <em>O que Assistir</em>.
            </p>
          </div>

          <button
            type="button"
            onClick={handleSaveProvidersOnly}
            disabled={savingProviders}
            className="inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-500/20 text-indigo-200 border border-indigo-400/40 hover:bg-indigo-500/30 font-semibold text-xs disabled:opacity-50 self-start sm:self-auto shrink-0"
          >
            <Save className="w-3.5 h-3.5" />
            {savingProviders ? 'Salvando...' : 'Salvar Plataformas'}
          </button>
        </div>

        <div className="p-5 space-y-4">
          {providersSavedMsg && (
            <div className="rounded-xl bg-emerald-500/15 border border-emerald-500/35 px-4 py-2.5 flex items-center justify-between gap-3 text-xs text-emerald-200">
              <span className="flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
                {providersSavedMsg}
              </span>
              <button
                type="button"
                onClick={() => onNavigate('watchlist')}
                className="text-emerald-300 hover:underline font-semibold shrink-0"
              >
                Voltar para a lista
              </button>
            </div>
          )}

          {availableProviders.length === 0 && myProviders.length === 0 ? (
            <p className="text-xs text-slate-400">
              Nenhuma plataforma de streaming disponível no catálogo ainda. Execute o job do{' '}
              <strong>TMDb</strong> no painel admin para importar onde cada título está disponível no Brasil.
            </p>
          ) : (
            <>
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="relative max-w-xs w-full">
                  <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    value={providerQuery}
                    onChange={(e) => setProviderQuery(e.target.value)}
                    placeholder="Buscar plataforma (ex.: Netflix, Max)..."
                    className="w-full pl-8 pr-3 py-1.5 rounded-xl bg-cinema-elevated border border-cinema-border text-xs text-white placeholder:text-slate-500 focus:outline-none focus:border-indigo-400"
                  />
                </div>
                <div className="flex items-center gap-3 text-xs text-slate-400">
                  <span>
                    <strong className="text-indigo-200">{myProviders.length}</strong> selecionada(s)
                  </span>
                  {myProviders.length > 0 && (
                    <button
                      type="button"
                      onClick={() => {
                        setMyProviders([]);
                        setProvidersSavedMsg(null);
                      }}
                      className="text-amber-300 hover:underline"
                    >
                      Limpar todas
                    </button>
                  )}
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
                {mergedProviders.map((sp) => (
                  <StreamingPlatformTile
                    key={sp.name}
                    provider={sp}
                    active={myProviders.includes(sp.name)}
                    onToggle={() => toggleMyProvider(sp.name)}
                  />
                ))}
              </div>
            </>
          )}
        </div>
      </section>

      {/* Profile Timezone Preference */}
      <section className="rounded-2xl bg-cinema-card border border-cinema-border p-5 space-y-3">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <h2 className="font-semibold text-base text-white flex items-center gap-2">
              <Globe className="w-4 h-4 text-sky-300" />
              Fuso Horário do Perfil
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              Os agendamentos internos sempre rodam em UTC. Este fuso é usado para exibir datas,
              históricos e horários equivalentes nas telas do sistema.
            </p>
          </div>
          <button
            type="button"
            onClick={handleSaveTimezone}
            disabled={savingTimezone}
            className="inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-xl bg-sky-500/20 text-sky-200 border border-sky-400/40 hover:bg-sky-500/30 font-semibold text-xs disabled:opacity-50 self-start sm:self-auto shrink-0"
          >
            <Save className="w-3.5 h-3.5" />
            {savingTimezone ? 'Salvando...' : 'Salvar Fuso'}
          </button>
        </div>

        {timezoneSavedMsg && (
          <div className="rounded-xl bg-emerald-500/15 border border-emerald-500/35 px-4 py-2 text-xs text-emerald-200 flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
            {timezoneSavedMsg}
          </div>
        )}

        <div className="flex flex-col sm:flex-row sm:items-center gap-3">
          <select
            value={timezone}
            onChange={(e) => {
              setTimezone(e.target.value);
              setTimezoneSavedMsg(null);
            }}
            className="flex-1 max-w-md px-3 py-2 rounded-xl bg-cinema-elevated border border-cinema-border text-xs text-white focus:outline-none focus:border-sky-400"
          >
            {timezoneOptions.map((tz) => (
              <option key={tz.value} value={tz.value}>
                {tz.label}
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={() => {
              setTimezone(getBrowserTimeZone());
              setTimezoneSavedMsg(null);
            }}
            className="px-3 py-2 rounded-xl bg-cinema-elevated border border-cinema-border text-xs text-slate-300 hover:text-white hover:border-slate-500 self-start sm:self-auto"
          >
            Detectar do navegador
          </button>

          <span className="text-xs text-slate-400">
            Agora neste fuso:{' '}
            <strong className="text-slate-200">{formatCurrentClockInTimeZone(timezone)}</strong>
          </span>
        </div>
      </section>
    </div>
  );
};
