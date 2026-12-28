import React from 'react';
import {
  Bookmark,
  CheckCircle2,
  Clock,
  EyeOff,
  Film,
  TrendingDown,
  TrendingUp,
  Trophy,
  Users,
} from 'lucide-react';
import type { TitleItem } from '../types';
import { RatingBadges } from './RatingBadges';

const TYPE_LABELS: Record<string, string> = {
  movie: 'Filme',
  tvSeries: 'Série',
  tvMiniSeries: 'Minissérie',
  tvMovie: 'Telefilme',
  documentary: 'Documentário',
};

interface TitleCardProps {
  title: TitleItem;
  rankPosition?: number;
  onToggleWatched: (title: TitleItem) => void;
  onToggleWatchlist: (title: TitleItem) => void;
  onToggleIgnored: (title: TitleItem) => void;
  onOpenDetail: (title: TitleItem) => void;
}

export const TitleCard: React.FC<TitleCardProps> = ({
  title,
  rankPosition,
  onToggleWatched,
  onToggleWatchlist,
  onToggleIgnored,
  onOpenDetail,
}) => {
  const displayTitle = title.pt_br_title || title.primary_title;
  const showOriginal = title.pt_br_title && title.pt_br_title !== title.primary_title;

  return (
    <div className="group rounded-2xl bg-cinema-card border border-cinema-border hover:border-amber-400/40 transition-all overflow-hidden flex flex-col shadow-lg shadow-black/20">
      <div className="flex gap-4 p-4 flex-1">
        {/* Poster */}
        <button
          onClick={() => onOpenDetail(title)}
          className="relative shrink-0 w-24 h-36 rounded-xl overflow-hidden bg-cinema-elevated border border-cinema-border focus:outline-none"
        >
          {title.poster_url ? (
            <img
              src={title.poster_url}
              alt={displayTitle}
              loading="lazy"
              className="w-full h-full object-cover group-hover:scale-105 transition-transform duration-300"
            />
          ) : (
            <div className="w-full h-full flex flex-col items-center justify-center text-slate-500 p-2 text-center">
              <Film className="w-7 h-7 mb-1 opacity-60" />
              <span className="text-[10px] leading-tight line-clamp-2">{displayTitle}</span>
            </div>
          )}
          {rankPosition !== undefined && (
            <div className="absolute top-1.5 left-1.5 px-1.5 py-0.5 rounded-md bg-black/80 text-[11px] font-bold text-amber-300 border border-amber-400/30">
              #{rankPosition}
            </div>
          )}
        </button>

        {/* Info */}
        <div className="flex-1 min-w-0 flex flex-col">
          <div className="flex items-start justify-between gap-2">
            <button
              onClick={() => onOpenDetail(title)}
              className="text-left group-hover:text-amber-300 transition-colors"
            >
              <h3 className="font-semibold text-base text-white leading-snug line-clamp-2">
                {displayTitle}
              </h3>
              {showOriginal && (
                <p className="text-xs text-slate-400 truncate mt-0.5">{title.primary_title}</p>
              )}
            </button>

            {/* Personalized Score */}
            <button
              onClick={() => onOpenDetail(title)}
              title="Ver composição da nota personalizada"
              className="shrink-0 flex flex-col items-end"
            >
              <div className="px-2.5 py-1 rounded-xl bg-gradient-to-br from-amber-400/20 to-orange-500/20 border border-amber-400/40 text-amber-300 font-bold text-base leading-none">
                {title.user_score !== null ? title.user_score.toFixed(2) : '—'}
              </div>
              {title.score_delta !== null && title.score_delta !== 0 && (
                <span
                  className={`mt-1 inline-flex items-center gap-0.5 text-[10px] font-semibold ${
                    title.score_delta > 0 ? 'text-emerald-400' : 'text-rose-400'
                  }`}
                >
                  {title.score_delta > 0 ? (
                    <TrendingUp className="w-3 h-3" />
                  ) : (
                    <TrendingDown className="w-3 h-3" />
                  )}
                  {title.score_delta > 0 ? `+${title.score_delta.toFixed(2)}` : title.score_delta.toFixed(2)}
                </span>
              )}
            </button>
          </div>

          {/* Metadata row */}
          <div className="mt-2 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-slate-400">
            <span className="px-1.5 py-0.5 rounded bg-cinema-elevated text-slate-200 border border-cinema-border text-[11px]">
              {TYPE_LABELS[title.title_type] || title.title_type}
            </span>
            {title.release_year && <span>{title.release_year}</span>}
            {title.runtime_minutes && (
              <span className="inline-flex items-center gap-1">
                <Clock className="w-3 h-3" />
                {title.runtime_minutes} min
              </span>
            )}
            {title.imdb_votes && (
              <span className="inline-flex items-center gap-1">
                <Users className="w-3 h-3" />
                {title.imdb_votes >= 1000
                  ? `${(title.imdb_votes / 1000).toFixed(title.imdb_votes >= 100000 ? 0 : 1)}k`
                  : title.imdb_votes}
              </span>
            )}
          </div>

          {/* Genres */}
          {title.genres.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1">
              {title.genres.slice(0, 3).map((g) => (
                <span
                  key={g}
                  className="text-[11px] px-2 py-0.5 rounded-full bg-slate-800/80 text-slate-300"
                >
                  {g}
                </span>
              ))}
            </div>
          )}

          {/* Multi-source Ratings */}
          <div className="mt-3">
            <RatingBadges ratings={title.ratings} compact />
          </div>

          {/* Awards & Nominations */}
          {((title.awards_wins ?? 0) > 0 || (title.awards_nominations ?? 0) > 0) && (
            <div className="mt-2 flex items-center gap-1.5 flex-wrap">
              <span
                title={title.awards_summary || undefined}
                className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-md bg-amber-400/10 text-amber-200 border border-amber-400/25"
              >
                <Trophy className="w-3 h-3 text-amber-400 shrink-0" />
                <span>
                  {[
                    (title.awards_wins ?? 0) > 0
                      ? `${title.awards_wins} ${title.awards_wins === 1 ? 'prêmio' : 'prêmios'}`
                      : null,
                    (title.awards_nominations ?? 0) > 0
                      ? `${title.awards_nominations} ${title.awards_nominations === 1 ? 'ind.' : 'inds.'}`
                      : null,
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </span>
              </span>
            </div>
          )}

          {/* Streaming */}
          {title.streaming_providers.length > 0 && (
            <div className="mt-2.5 flex items-center gap-1.5 flex-wrap">
              <span className="text-[10px] uppercase tracking-wider text-slate-500">Onde ver:</span>
              {title.streaming_providers.slice(0, 3).map((sp) => (
                <span
                  key={sp.name}
                  className="text-[11px] px-1.5 py-0.5 rounded bg-indigo-500/15 text-indigo-200 border border-indigo-400/25"
                >
                  {sp.name}
                </span>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Action Footer */}
      <div className="px-4 py-2.5 bg-cinema-elevated/60 border-t border-cinema-border flex items-center justify-between gap-2">
        <button
          onClick={() => onToggleWatched(title)}
          className={`flex-1 inline-flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition ${
            title.user_state.watched
              ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40'
              : 'bg-cinema-card text-slate-200 border border-cinema-border hover:border-emerald-400/50 hover:text-emerald-300'
          }`}
        >
          <CheckCircle2 className="w-3.5 h-3.5" />
          {title.user_state.watched ? 'Assistido' : 'Já assisti'}
        </button>

        <button
          onClick={() => onToggleWatchlist(title)}
          title="Quero assistir"
          className={`inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-medium transition ${
            title.user_state.watchlist
              ? 'bg-amber-400/20 text-amber-300 border border-amber-400/40'
              : 'bg-cinema-card text-slate-300 border border-cinema-border hover:border-amber-400/40 hover:text-amber-300'
          }`}
        >
          <Bookmark className="w-3.5 h-3.5" />
          <span className="hidden sm:inline">Lista</span>
        </button>

        <button
          onClick={() => onToggleIgnored(title)}
          title={title.user_state.ignored ? 'Remover dos ignorados' : 'Não tenho interesse'}
          className={`inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-medium transition ${
            title.user_state.ignored
              ? 'bg-rose-500/20 text-rose-300 border border-rose-500/40'
              : 'bg-cinema-card text-slate-400 border border-cinema-border hover:border-rose-400/40 hover:text-rose-300'
          }`}
        >
          <EyeOff className="w-3.5 h-3.5" />
        </button>
      </div>
    </div>
  );
};
