import React, { useCallback, useEffect, useState } from 'react';
import {
  ChevronLeft,
  ChevronRight,
  Database,
  Filter,
  Search,
  SlidersHorizontal,
} from 'lucide-react';
import { api } from '../api/client';
import type { CatalogStats, TitleItem, User } from '../types';
import { TitleCard } from '../components/TitleCard';
import { TitleDetailModal } from '../components/TitleDetailModal';
import type { PageKey } from '../components/Layout';

type StatusTab = 'unwatched' | 'watchlist' | 'watched' | 'ignored' | 'all';

const TYPE_OPTIONS = [
  { value: '', label: 'Todos os tipos' },
  { value: 'movie', label: 'Filmes' },
  { value: 'tvSeries', label: 'Séries' },
  { value: 'tvMiniSeries', label: 'Minisséries' },
  { value: 'tvMovie', label: 'Telefilmes' },
];

const SORT_OPTIONS = [
  { value: 'score_desc', label: 'Meu Ranking (Maior Score)' },
  { value: 'score_delta_desc', label: 'Maiores altas recentes' },
  { value: 'votes_desc', label: 'Mais votados' },
  { value: 'year_asc', label: 'Mais antigos primeiro' },
  { value: 'year_desc', label: 'Mais recentes primeiro' },
];

interface WatchListPageProps {
  user: User;
  onNavigate: (page: PageKey) => void;
}

export const WatchListPage: React.FC<WatchListPageProps> = ({ user, onNavigate }) => {
  const [statusTab, setStatusTab] = useState<StatusTab>('unwatched');
  const [search, setSearch] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [titleType, setTitleType] = useState('');
  const [genre, setGenre] = useState('');
  const [yearFrom, setYearFrom] = useState('');
  const [yearTo, setYearTo] = useState('');
  const [sort, setSort] = useState('score_desc');
  const [page, setPage] = useState(1);

  const [items, setItems] = useState<TitleItem[]>([]);
  const [total, setTotal] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [stats, setStats] = useState<CatalogStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedTitle, setSelectedTitle] = useState<TitleItem | null>(null);

  useEffect(() => {
    const t = setTimeout(() => {
      setDebouncedSearch(search);
      setPage(1);
    }, 300);
    return () => clearTimeout(t);
  }, [search]);

  const loadStats = useCallback(async () => {
    try {
      const s = await api.getCatalogStats();
      setStats(s);
    } catch {
      // non-fatal
    }
  }, []);

  const loadTitles = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.getTitles({
        status: statusTab,
        search: debouncedSearch || undefined,
        title_type: titleType || undefined,
        genre: genre || undefined,
        year_from: yearFrom ? Number(yearFrom) : undefined,
        year_to: yearTo ? Number(yearTo) : undefined,
        sort,
        page,
        page_size: 24,
      });
      setItems(res.items);
      setTotal(res.total);
      setTotalPages(res.total_pages);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao carregar catálogo');
    } finally {
      setLoading(false);
    }
  }, [statusTab, debouncedSearch, titleType, genre, yearFrom, yearTo, sort, page]);

  useEffect(() => {
    loadStats();
  }, [loadStats]);

  useEffect(() => {
    loadTitles();
  }, [loadTitles]);

  const updateStateOptimistically = async (
    title: TitleItem,
    patch: { watched?: boolean; watchlist?: boolean; ignored?: boolean }
  ) => {
    try {
      const newState = await api.updateTitleState(title.id, patch);
      setItems((prev) =>
        prev
          .map((item) => (item.id === title.id ? { ...item, user_state: newState } : item))
          .filter((item) => {
            if (statusTab === 'unwatched') return !item.user_state.watched && !item.user_state.ignored;
            if (statusTab === 'watched') return item.user_state.watched;
            if (statusTab === 'watchlist') return item.user_state.watchlist && !item.user_state.watched;
            if (statusTab === 'ignored') return item.user_state.ignored;
            return true;
          })
      );
      loadStats();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao atualizar status');
    }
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
      <div className="rounded-2xl bg-cinema-card border border-cinema-border p-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-3">
        <div className="lg:col-span-2 relative">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Buscar título ou IMDb ID (tt...)"
            className="w-full pl-9 pr-3 py-2 rounded-xl bg-cinema-elevated border border-cinema-border text-sm text-white placeholder:text-slate-500 focus:outline-none focus:border-amber-400"
          />
        </div>

        <select
          value={titleType}
          onChange={(e) => {
            setTitleType(e.target.value);
            setPage(1);
          }}
          className="px-3 py-2 rounded-xl bg-cinema-elevated border border-cinema-border text-sm text-white focus:outline-none focus:border-amber-400"
        >
          {TYPE_OPTIONS.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>

        <select
          value={genre}
          onChange={(e) => {
            setGenre(e.target.value);
            setPage(1);
          }}
          className="px-3 py-2 rounded-xl bg-cinema-elevated border border-cinema-border text-sm text-white focus:outline-none focus:border-amber-400"
        >
          <option value="">Todos os gêneros</option>
          {(stats?.genres || []).map((g) => (
            <option key={g} value={g}>
              {g}
            </option>
          ))}
        </select>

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

        <select
          value={sort}
          onChange={(e) => {
            setSort(e.target.value);
            setPage(1);
          }}
          className="px-3 py-2 rounded-xl bg-cinema-elevated border border-cinema-border text-sm text-white focus:outline-none focus:border-amber-400"
        >
          {SORT_OPTIONS.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>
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
          ) : (
            <>
              <h2 className="text-lg font-semibold text-white">Nenhum título encontrado</h2>
              <p className="text-sm text-slate-400">
                Tente limpar alguns filtros ou trocar a aba de status acima.
              </p>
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
                rankPosition={sort === 'score_desc' ? (page - 1) * 24 + idx + 1 : undefined}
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

      <TitleDetailModal title={selectedTitle} onClose={() => setSelectedTitle(null)} />
    </div>
  );
};
