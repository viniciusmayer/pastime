import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Check,
  ChevronLeft,
  ChevronRight,
  Database,
  Film,
  Filter,
  RotateCcw,
  SlidersHorizontal,
  Sparkles,
  Tag,
  Trophy,
  Tv,
  X,
} from 'lucide-react';
import { api } from '../api/client';
import type { CatalogStats, TitleItem, User, UserTitleState } from '../types';
import { TitleCard } from '../components/TitleCard';
import { TitleDetailModal } from '../components/TitleDetailModal';
import { MultiSelectDropdown } from '../components/MultiSelectDropdown';
import type { PageKey } from '../components/Layout';

type StatusTab = 'unwatched' | 'watchlist' | 'watched' | 'ignored' | 'all';
type GenreMode = 'or' | 'and';

const PAGE_SIZE = 24;

const TYPE_OPTIONS = [
  { value: 'movie', label: 'Filmes' },
  { value: 'tvSeries', label: 'Séries' },
  { value: 'tvMiniSeries', label: 'Minisséries' },
  { value: 'tvMovie', label: 'Telefilmes' },
];

const AWARDS_OPTIONS = [
  { value: 'won', label: 'Premiados' },
  { value: 'nominated', label: 'Indicados' },
];

const SORT_OPTIONS = [
  { value: 'score_desc', label: 'Meu Ranking (Maior Score)' },
  { value: 'score_delta_desc', label: 'Maiores altas recentes' },
  { value: 'votes_desc', label: 'Mais votados' },
  { value: 'awards_desc', label: 'Mais premiados' },
  { value: 'year_asc', label: 'Mais antigos primeiro' },
  { value: 'year_desc', label: 'Mais recentes primeiro' },
];

interface UndoToastState {
  titleId: number;
  titleLabel: string;
  actionLabel: string;
  previousState: Pick<UserTitleState, 'watched' | 'watchlist' | 'ignored'>;
}

interface WatchListPageProps {
  user: User;
  onNavigate: (page: PageKey) => void;
}

function itemBelongsToTab(tab: StatusTab, state: UserTitleState): boolean {
  if (tab === 'unwatched') return !state.watched && !state.ignored;
  if (tab === 'watched') return state.watched;
  if (tab === 'watchlist') return state.watchlist && !state.watched;
  if (tab === 'ignored') return state.ignored;
  return true;
}

export const WatchListPage: React.FC<WatchListPageProps> = ({ user, onNavigate }) => {
  const [statusTab, setStatusTab] = useState<StatusTab>('unwatched');
  const [selectedTypes, setSelectedTypes] = useState<string[]>([]);
  const [selectedGenres, setSelectedGenres] = useState<string[]>([]);
  const [genreMode, setGenreMode] = useState<GenreMode>('or');
  const [selectedProviders, setSelectedProviders] = useState<string[]>([]);
  const [myStreamings, setMyStreamings] = useState(false);
  const [selectedAwards, setSelectedAwards] = useState<string[]>([]);
  const [yearFrom, setYearFrom] = useState('');
  const [yearTo, setYearTo] = useState('');
  const [scoreFrom, setScoreFrom] = useState('');
  const [scoreTo, setScoreTo] = useState('');
  const [debouncedRanges, setDebouncedRanges] = useState({
    yearFrom: '',
    yearTo: '',
    scoreFrom: '',
    scoreTo: '',
  });
  const [sort, setSort] = useState('score_desc');
  const [page, setPage] = useState(1);

  useEffect(() => {
    const t = setTimeout(() => {
      setDebouncedRanges({ yearFrom, yearTo, scoreFrom, scoreTo });
    }, 250);
    return () => clearTimeout(t);
  }, [yearFrom, yearTo, scoreFrom, scoreTo]);

  const [items, setItems] = useState<TitleItem[]>([]);
  const [total, setTotal] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [stats, setStats] = useState<CatalogStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedTitle, setSelectedTitle] = useState<TitleItem | null>(null);
  const [undoToast, setUndoToast] = useState<UndoToastState | null>(null);

  const requestSeqRef = useRef(0);
  const toastTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    };
  }, []);

  const loadStats = useCallback(async () => {
    try {
      const s = await api.getCatalogStats();
      setStats(s);
    } catch {
      // non-fatal
    }
  }, []);

  const loadTitles = useCallback(
    async (opts?: { silent?: boolean; targetPage?: number }) => {
      const silent = opts?.silent ?? false;
      const effectivePage = opts?.targetPage ?? page;
      const seq = ++requestSeqRef.current;

      if (!silent) {
        setLoading(true);
      }
      setError(null);
      try {
        const parsedMinScore =
          debouncedRanges.scoreFrom.trim() !== '' ? Number(debouncedRanges.scoreFrom) : undefined;
        const parsedMaxScore =
          debouncedRanges.scoreTo.trim() !== '' ? Number(debouncedRanges.scoreTo) : undefined;

        const res = await api.getTitles({
          status: statusTab,
          title_type: selectedTypes.length > 0 ? selectedTypes : undefined,
          genre: selectedGenres.length > 0 ? selectedGenres : undefined,
          genre_mode: selectedGenres.length > 1 ? genreMode : undefined,
          streaming_provider: selectedProviders.length > 0 ? selectedProviders : undefined,
          my_streamings: myStreamings ? true : undefined,
          awards: selectedAwards.length > 0 ? selectedAwards : undefined,
          year_from: debouncedRanges.yearFrom.trim() !== '' ? Number(debouncedRanges.yearFrom) : undefined,
          year_to: debouncedRanges.yearTo.trim() !== '' ? Number(debouncedRanges.yearTo) : undefined,
          min_score:
            parsedMinScore !== undefined && !Number.isNaN(parsedMinScore)
              ? Math.max(0, Math.min(10, parsedMinScore))
              : undefined,
          max_score:
            parsedMaxScore !== undefined && !Number.isNaN(parsedMaxScore)
              ? Math.max(0, Math.min(10, parsedMaxScore))
              : undefined,
          sort,
          page: effectivePage,
          page_size: PAGE_SIZE,
        });

        if (seq !== requestSeqRef.current) return;

        // If the current page became empty after marking items watched, step back cleanly
        if (effectivePage > 1 && res.items.length === 0 && res.total > 0) {
          const fallbackPage = Math.max(1, Math.min(effectivePage - 1, res.total_pages));
          setPage(fallbackPage);
          return;
        }

        setItems(res.items);
        setTotal(res.total);
        setTotalPages(res.total_pages);
      } catch (err) {
        if (seq !== requestSeqRef.current) return;
        setError(err instanceof Error ? err.message : 'Erro ao carregar catálogo');
      } finally {
        if (!silent && seq === requestSeqRef.current) {
          setLoading(false);
        }
      }
    },
    [
      statusTab,
      selectedTypes,
      selectedGenres,
      genreMode,
      selectedProviders,
      myStreamings,
      selectedAwards,
      debouncedRanges,
      sort,
      page,
    ]
  );

  useEffect(() => {
    loadStats();
  }, [loadStats]);

  useEffect(() => {
    loadTitles();
  }, [loadTitles]);

  const showUndoToast = (toast: UndoToastState) => {
    if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    setUndoToast(toast);
    toastTimerRef.current = setTimeout(() => {
      setUndoToast(null);
    }, 6000);
  };

  const updateStateOptimistically = async (
    title: TitleItem,
    patch: { watched?: boolean; watchlist?: boolean; ignored?: boolean }
  ) => {
    const previousState: Pick<UserTitleState, 'watched' | 'watchlist' | 'ignored'> = {
      watched: title.user_state.watched,
      watchlist: title.user_state.watchlist,
      ignored: title.user_state.ignored,
    };

    const optimisticState: UserTitleState = {
      ...title.user_state,
      watched: patch.watched ?? title.user_state.watched,
      watchlist:
        patch.watchlist !== undefined
          ? patch.watchlist
          : patch.watched
            ? false
            : patch.ignored
              ? false
              : title.user_state.watchlist,
      ignored:
        patch.ignored !== undefined
          ? patch.ignored
          : patch.watched || patch.watchlist
            ? false
            : title.user_state.ignored,
    };

    const leavesCurrentTab = !itemBelongsToTab(statusTab, optimisticState);
    const displayTitle = title.pt_br_title || title.primary_title;

    // Immediate optimistic update (no skeleton flash)
    setItems((prev) =>
      prev
        .map((item) => (item.id === title.id ? { ...item, user_state: optimisticState } : item))
        .filter((item) => itemBelongsToTab(statusTab, item.user_state))
    );
    if (leavesCurrentTab) {
      setTotal((prev) => Math.max(0, prev - 1));
    }

    let actionLabel = 'Status atualizado';
    if (patch.watched === true) actionLabel = 'Marcado como assistido';
    else if (patch.watched === false) actionLabel = 'Removido dos assistidos';
    else if (patch.ignored === true) actionLabel = 'Marcado como ignorado';
    else if (patch.ignored === false) actionLabel = 'Removido dos ignorados';
    else if (patch.watchlist === true) actionLabel = 'Adicionado à lista';
    else if (patch.watchlist === false) actionLabel = 'Removido da lista';

    showUndoToast({
      titleId: title.id,
      titleLabel: displayTitle,
      actionLabel,
      previousState,
    });

    try {
      await api.updateTitleState(title.id, patch);
      loadStats();
      // Silently replenish the current page so the grid stays full (24 cards) and never skips titles
      if (leavesCurrentTab) {
        await loadTitles({ silent: true });
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao atualizar status');
      loadTitles({ silent: true });
    }
  };

  const handleUndoToast = async () => {
    if (!undoToast) return;
    const target = undoToast;
    setUndoToast(null);
    if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    try {
      await api.updateTitleState(target.titleId, target.previousState);
      loadStats();
      await loadTitles({ silent: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao desfazer alteração');
    }
  };

  const userStreamingProviders = stats?.user_streaming_providers || [];

  const genreOptions = useMemo(
    () => (stats?.genres || []).map((g) => ({ value: g, label: g })),
    [stats?.genres]
  );

  const streamingOptions = useMemo(
    () =>
      (stats?.streaming_providers || []).map((sp) => ({
        value: sp.name,
        label: sp.name,
        count: sp.count,
        logoUrl: sp.logo_url,
      })),
    [stats?.streaming_providers]
  );

  const genreSummary = useMemo(() => {
    if (selectedGenres.length === 0) return 'Todos os gêneros';
    if (selectedGenres.length === 1) return selectedGenres[0];
    return `${selectedGenres.length} gêneros (${genreMode === 'and' ? 'E' : 'OU'})`;
  }, [selectedGenres, genreMode]);

  const streamingSummary = useMemo(() => {
    if (!myStreamings && selectedProviders.length === 0) return 'Onde ver (Todas)';
    if (myStreamings && selectedProviders.length === 0) {
      return `Minhas plataformas (${userStreamingProviders.length})`;
    }
    if (myStreamings && selectedProviders.length > 0) {
      return `Minhas + ${selectedProviders.length}`;
    }
    if (selectedProviders.length === 1) return selectedProviders[0];
    return `${selectedProviders[0]} +${selectedProviders.length - 1}`;
  }, [myStreamings, selectedProviders, userStreamingProviders.length]);

  const awardsSummary = useMemo(() => {
    if (selectedAwards.length === 0) return 'Premiações (Todas)';
    if (selectedAwards.length === 2) return 'Premiados ou indicados';
    return selectedAwards[0] === 'won' ? 'Premiados' : 'Indicados';
  }, [selectedAwards]);

  const hasAnyFilter =
    selectedTypes.length > 0 ||
    selectedGenres.length > 0 ||
    selectedProviders.length > 0 ||
    myStreamings ||
    selectedAwards.length > 0 ||
    yearFrom.trim() !== '' ||
    yearTo.trim() !== '' ||
    scoreFrom.trim() !== '' ||
    scoreTo.trim() !== '';

  const clearAllFilters = () => {
    setSelectedTypes([]);
    setSelectedGenres([]);
    setGenreMode('or');
    setSelectedProviders([]);
    setMyStreamings(false);
    setSelectedAwards([]);
    setYearFrom('');
    setYearTo('');
    setScoreFrom('');
    setScoreTo('');
    setPage(1);
  };

  const tabs: { key: StatusTab; label: string; count?: number }[] = [
    {
      key: 'unwatched',
      label: 'Para Assistir',
      count: stats ? Math.max(0, stats.total_titles - stats.watched_count - stats.ignored_count) : undefined,
    },
    { key: 'watchlist', label: 'Quero Assistir', count: stats?.watchlist_count },
    { key: 'watched', label: 'Já Assistidos', count: stats?.watched_count },
    { key: 'ignored', label: 'Ignorados', count: stats?.ignored_count },
    { key: 'all', label: 'Todos', count: stats?.total_titles },
  ];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white">Sugestões — O que Assistir</h1>
          <p className="text-sm text-slate-400 mt-1">
            Ordenado automaticamente pelos seus pesos personalizados entre IMDb, Rotten Tomatoes,
            Metacritic, Letterboxd, TMDb e Trakt.
          </p>
        </div>
        <button
          onClick={() => onNavigate('ranking')}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-amber-400/15 text-amber-300 border border-amber-400/30 hover:bg-amber-400/25 text-sm font-semibold self-start sm:self-auto"
        >
          <SlidersHorizontal className="w-4 h-4" />
          Ajustar meus critérios
        </button>
      </div>

      {/* Status Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-cinema-border pb-3">
        {tabs.map((tab) => {
          const active = statusTab === tab.key;
          return (
            <button
              key={tab.key}
              onClick={() => {
                setStatusTab(tab.key);
                setPage(1);
              }}
              className={`px-3.5 py-2 rounded-xl text-sm font-medium transition flex items-center gap-2 ${
                active
                  ? 'bg-amber-400 text-slate-950 font-semibold'
                  : 'bg-cinema-card text-slate-300 border border-cinema-border hover:border-slate-500'
              }`}
            >
              <span>{tab.label}</span>
              {tab.count !== undefined && (
                <span
                  className={`text-xs px-1.5 py-0.5 rounded-md ${
                    active ? 'bg-black/20 text-slate-950' : 'bg-cinema-elevated text-slate-400'
                  }`}
                >
                  {tab.count.toLocaleString('pt-BR')}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* Filters Bar */}
      <div className="rounded-2xl bg-cinema-card border border-cinema-border p-4 space-y-3">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          {/* Multi-select: Types */}
          <MultiSelectDropdown
            placeholder="Todos os tipos"
            icon={<Film className="w-4 h-4" />}
            options={TYPE_OPTIONS}
            selected={selectedTypes}
            onChange={(next) => {
              setSelectedTypes(next);
              setPage(1);
            }}
          />

          {/* Multi-select: Genres with OR / AND toggle */}
          <MultiSelectDropdown
            placeholder="Todos os gêneros"
            icon={<Tag className="w-4 h-4" />}
            options={genreOptions}
            selected={selectedGenres}
            summaryText={genreSummary}
            searchable
            searchPlaceholder="Buscar gênero..."
            onChange={(next) => {
              setSelectedGenres(next);
              setPage(1);
            }}
            headerSlot={
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] font-medium text-slate-300">Combinar gêneros:</span>
                <div className="inline-flex rounded-lg bg-cinema-card p-0.5 border border-cinema-border">
                  <button
                    type="button"
                    onClick={() => {
                      setGenreMode('or');
                      setPage(1);
                    }}
                    className={`px-2 py-0.5 rounded-md text-[11px] font-semibold transition ${
                      genreMode === 'or'
                        ? 'bg-amber-400 text-slate-950'
                        : 'text-slate-400 hover:text-white'
                    }`}
                  >
                    OU (qualquer)
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setGenreMode('and');
                      setPage(1);
                    }}
                    className={`px-2 py-0.5 rounded-md text-[11px] font-semibold transition ${
                      genreMode === 'and'
                        ? 'bg-amber-400 text-slate-950'
                        : 'text-slate-400 hover:text-white'
                    }`}
                  >
                    E (todos)
                  </button>
                </div>
              </div>
            }
          />

          {/* Multi-select: Streaming ("Onde ver") + My Platforms */}
          <MultiSelectDropdown
            placeholder="Onde ver (Todas)"
            icon={<Tv className="w-4 h-4" />}
            options={streamingOptions}
            selected={selectedProviders}
            summaryText={streamingSummary}
            hasActiveSelection={myStreamings || selectedProviders.length > 0}
            searchable
            searchPlaceholder="Buscar plataforma..."
            emptyMessage="Nenhuma plataforma encontrada no catálogo."
            onChange={(next) => {
              setSelectedProviders(next);
              setPage(1);
            }}
            onClearAll={() => {
              setSelectedProviders([]);
              setMyStreamings(false);
              setPage(1);
            }}
            headerSlot={
              <div className="space-y-2">
                <button
                  type="button"
                  onClick={() => {
                    setMyStreamings((prev) => !prev);
                    setPage(1);
                  }}
                  className={`w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl border text-left text-xs transition ${
                    myStreamings
                      ? 'bg-indigo-500/20 border-indigo-400/60 text-indigo-200 font-semibold'
                      : 'bg-cinema-card border-cinema-border text-slate-200 hover:border-indigo-400/40'
                  }`}
                >
                  <span className="flex items-center gap-2 min-w-0">
                    <span
                      className={`w-4 h-4 rounded flex items-center justify-center border shrink-0 ${
                        myStreamings
                          ? 'bg-indigo-400 border-indigo-400 text-slate-950'
                          : 'border-slate-500 bg-cinema-elevated'
                      }`}
                    >
                      {myStreamings && <Check className="w-3 h-3 stroke-[3]" />}
                    </span>
                    <span className="truncate">Nas que eu tenho acesso</span>
                  </span>
                  <span className="text-[11px] font-mono text-indigo-300 shrink-0">
                    {userStreamingProviders.length}
                  </span>
                </button>
                <div className="flex items-center justify-between px-1 text-[11px] text-slate-400">
                  <span className="truncate">
                    {userStreamingProviders.length > 0
                      ? userStreamingProviders.slice(0, 2).join(', ') +
                        (userStreamingProviders.length > 2
                          ? ` +${userStreamingProviders.length - 2}`
                          : '')
                      : 'Nenhuma plataforma configurada'}
                  </span>
                  <button
                    type="button"
                    onClick={() => onNavigate('ranking')}
                    className="text-amber-300 hover:underline font-medium shrink-0 ml-2"
                  >
                    Configurar
                  </button>
                </div>
              </div>
            }
          />

          {/* Multi-select: Awards ("Premiações") */}
          <MultiSelectDropdown
            placeholder="Premiações (Todas)"
            icon={<Trophy className="w-4 h-4" />}
            options={AWARDS_OPTIONS}
            selected={selectedAwards}
            summaryText={awardsSummary}
            onChange={(next) => {
              setSelectedAwards(next);
              setPage(1);
            }}
          />

          {/* Year Range */}
          <div className="flex gap-2">
            <input
              type="number"
              placeholder="Ano de"
              value={yearFrom}
              onChange={(e) => {
                setYearFrom(e.target.value);
                setPage(1);
              }}
              className="w-1/2 px-2.5 py-2 rounded-xl bg-cinema-elevated border border-cinema-border text-sm text-white placeholder:text-slate-500 focus:outline-none focus:border-amber-400"
            />
            <input
              type="number"
              placeholder="Até"
              value={yearTo}
              onChange={(e) => {
                setYearTo(e.target.value);
                setPage(1);
              }}
              className="w-1/2 px-2.5 py-2 rounded-xl bg-cinema-elevated border border-cinema-border text-sm text-white placeholder:text-slate-500 focus:outline-none focus:border-amber-400"
            />
          </div>

          {/* Ranking Score Range */}
          <div className="flex gap-2">
            <input
              type="number"
              min={0}
              max={10}
              step={0.1}
              placeholder="Nota de"
              value={scoreFrom}
              onChange={(e) => {
                setScoreFrom(e.target.value);
                setPage(1);
              }}
              className="w-1/2 px-2.5 py-2 rounded-xl bg-cinema-elevated border border-cinema-border text-sm text-white placeholder:text-slate-500 focus:outline-none focus:border-amber-400"
            />
            <input
              type="number"
              min={0}
              max={10}
              step={0.1}
              placeholder="Até"
              value={scoreTo}
              onChange={(e) => {
                setScoreTo(e.target.value);
                setPage(1);
              }}
              className="w-1/2 px-2.5 py-2 rounded-xl bg-cinema-elevated border border-cinema-border text-sm text-white placeholder:text-slate-500 focus:outline-none focus:border-amber-400"
            />
          </div>

          {/* Sort */}
          <select
            value={sort}
            onChange={(e) => {
              setSort(e.target.value);
              setPage(1);
            }}
            className="sm:col-span-2 px-3 py-2 rounded-xl bg-cinema-elevated border border-cinema-border text-sm text-white focus:outline-none focus:border-amber-400"
          >
            {SORT_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
        </div>

        {/* Active Filter Chips */}
        {hasAnyFilter && (
          <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-cinema-border text-xs">
            <span className="text-slate-500 inline-flex items-center gap-1">
              <Sparkles className="w-3.5 h-3.5 text-amber-400" /> Filtros ativos:
            </span>
            {selectedTypes.map((t) => (
              <button
                key={`type-${t}`}
                onClick={() => {
                  setSelectedTypes((prev) => prev.filter((x) => x !== t));
                  setPage(1);
                }}
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-cinema-elevated border border-cinema-border text-slate-200 hover:border-amber-400/50"
              >
                {TYPE_OPTIONS.find((o) => o.value === t)?.label || t}
                <X className="w-3 h-3 text-slate-400" />
              </button>
            ))}
            {selectedGenres.map((g) => (
              <button
                key={`genre-${g}`}
                onClick={() => {
                  setSelectedGenres((prev) => prev.filter((x) => x !== g));
                  setPage(1);
                }}
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-cinema-elevated border border-cinema-border text-slate-200 hover:border-amber-400/50"
              >
                {g}
                <X className="w-3 h-3 text-slate-400" />
              </button>
            ))}
            {myStreamings && (
              <button
                onClick={() => {
                  setMyStreamings(false);
                  setPage(1);
                }}
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-indigo-500/20 border border-indigo-400/40 text-indigo-200 hover:border-indigo-300"
              >
                Minhas plataformas ({userStreamingProviders.length})
                <X className="w-3 h-3" />
              </button>
            )}
            {selectedProviders.map((p) => (
              <button
                key={`sp-${p}`}
                onClick={() => {
                  setSelectedProviders((prev) => prev.filter((x) => x !== p));
                  setPage(1);
                }}
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-indigo-500/15 border border-indigo-400/30 text-indigo-200 hover:border-indigo-300"
              >
                {p}
                <X className="w-3 h-3" />
              </button>
            ))}
            {selectedAwards.map((a) => (
              <button
                key={`award-${a}`}
                onClick={() => {
                  setSelectedAwards((prev) => prev.filter((x) => x !== a));
                  setPage(1);
                }}
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-amber-400/15 border border-amber-400/35 text-amber-200 hover:border-amber-300"
              >
                <Trophy className="w-3 h-3 text-amber-400" />
                {a === 'won' ? 'Premiados' : 'Indicados'}
                <X className="w-3 h-3" />
              </button>
            ))}
            {(scoreFrom.trim() !== '' || scoreTo.trim() !== '') && (
              <button
                onClick={() => {
                  setScoreFrom('');
                  setScoreTo('');
                  setPage(1);
                }}
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-amber-400/15 border border-amber-400/35 text-amber-200"
              >
                Nota {scoreFrom || '0'}–{scoreTo || '10'}
                <X className="w-3 h-3" />
              </button>
            )}
            <button
              onClick={clearAllFilters}
              className="ml-auto text-amber-300 hover:underline font-medium"
            >
              Limpar filtros
            </button>
          </div>
        )}
      </div>

      {error && (
        <div className="p-4 rounded-xl bg-rose-500/15 border border-rose-500/30 text-sm text-rose-300">
          {error}
        </div>
      )}

      {/* Results Grid */}
      {loading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {Array.from({ length: 6 }).map((_, idx) => (
            <div
              key={idx}
              className="h-56 rounded-2xl bg-cinema-card border border-cinema-border animate-pulse"
            />
          ))}
        </div>
      ) : items.length === 0 ? (
        <div className="rounded-2xl bg-cinema-card border border-cinema-border p-10 text-center space-y-4">
          <div className="w-12 h-12 mx-auto rounded-2xl bg-cinema-elevated flex items-center justify-center text-slate-400">
            {stats?.total_titles === 0 ? (
              <Database className="w-6 h-6 text-amber-400" />
            ) : (
              <Filter className="w-6 h-6" />
            )}
          </div>
          {stats?.total_titles === 0 ? (
            <>
              <h2 className="text-lg font-semibold text-white">Catálogo ainda vazio</h2>
              <p className="text-sm text-slate-400 max-w-md mx-auto">
                A base de dados foi iniciada zerada. Execute o job do <strong>IMDb</strong> no
                painel de administração para importar os filmes e séries iniciais e depois enriqueça
                com TMDb, Rotten Tomatoes, Metacritic, Letterboxd e Trakt.
              </p>
              {user.role === 'admin' && (
                <button
                  onClick={() => onNavigate('admin')}
                  className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-amber-400 text-slate-950 font-semibold text-sm hover:bg-amber-300"
                >
                  Ir para Fontes & Cronjobs
                </button>
              )}
            </>
          ) : myStreamings && userStreamingProviders.length === 0 && selectedProviders.length === 0 ? (
            <>
              <h2 className="text-lg font-semibold text-white">
                Você ainda não configurou suas plataformas
              </h2>
              <p className="text-sm text-slate-400 max-w-md mx-auto">
                Selecione em <strong>Meus Critérios</strong> quais serviços de streaming você assina
                para usar o filtro <em>"Nas que eu tenho acesso"</em>.
              </p>
              <button
                onClick={() => onNavigate('ranking')}
                className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-indigo-500 text-white font-semibold text-sm hover:bg-indigo-400"
              >
                <Tv className="w-4 h-4" />
                Configurar minhas plataformas
              </button>
            </>
          ) : (
            <>
              <h2 className="text-lg font-semibold text-white">Nenhum título encontrado</h2>
              <p className="text-sm text-slate-400">
                Tente limpar alguns filtros ou trocar a aba de status acima.
              </p>
              {hasAnyFilter && (
                <button
                  onClick={clearAllFilters}
                  className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-cinema-elevated border border-cinema-border text-sm text-amber-300 hover:border-amber-400/50"
                >
                  Limpar filtros
                </button>
              )}
            </>
          )}
        </div>
      ) : (
        <>
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>
              Exibindo {items.length} de {total.toLocaleString('pt-BR')} título(s)
            </span>
            <span>
              Página {page} de {totalPages}
            </span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {items.map((item, idx) => (
              <TitleCard
                key={item.id}
                title={item}
                rankPosition={sort === 'score_desc' ? (page - 1) * PAGE_SIZE + idx + 1 : undefined}
                onToggleWatched={(t) =>
                  updateStateOptimistically(t, { watched: !t.user_state.watched })
                }
                onToggleWatchlist={(t) =>
                  updateStateOptimistically(t, { watchlist: !t.user_state.watchlist })
                }
                onToggleIgnored={(t) =>
                  updateStateOptimistically(t, { ignored: !t.user_state.ignored })
                }
                onOpenDetail={setSelectedTitle}
              />
            ))}
          </div>

          {/* Pagination */}
          {totalPages > 1 && (
            <div className="flex items-center justify-center gap-3 pt-4">
              <button
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="inline-flex items-center gap-1 px-3.5 py-2 rounded-xl bg-cinema-card border border-cinema-border text-sm text-slate-200 disabled:opacity-40 hover:border-amber-400/50"
              >
                <ChevronLeft className="w-4 h-4" /> Anterior
              </button>
              <span className="text-sm text-slate-300">
                Página <strong>{page}</strong> de {totalPages}
              </span>
              <button
                disabled={page >= totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                className="inline-flex items-center gap-1 px-3.5 py-2 rounded-xl bg-cinema-card border border-cinema-border text-sm text-slate-200 disabled:opacity-40 hover:border-amber-400/50"
              >
                Próxima <ChevronRight className="w-4 h-4" />
              </button>
            </div>
          )}
        </>
      )}

      {/* Undo Toast */}
      {undoToast && (
        <div className="fixed bottom-5 right-5 z-50 max-w-md rounded-2xl bg-cinema-card border border-amber-400/40 shadow-2xl shadow-black/70 px-4 py-3 flex items-center gap-3 text-sm">
          <div className="min-w-0">
            <div className="text-xs font-semibold text-amber-300">{undoToast.actionLabel}</div>
            <div className="text-xs text-slate-200 truncate">{undoToast.titleLabel}</div>
          </div>
          <button
            type="button"
            onClick={handleUndoToast}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-amber-400 text-slate-950 font-bold text-xs hover:bg-amber-300 shrink-0"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            Desfazer
          </button>
          <button
            type="button"
            onClick={() => setUndoToast(null)}
            className="p-1 text-slate-400 hover:text-white shrink-0"
            aria-label="Fechar aviso"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      <TitleDetailModal title={selectedTitle} onClose={() => setSelectedTitle(null)} />
    </div>
  );
};
