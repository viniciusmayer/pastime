import React from 'react';
import type { TitleRating } from '../types';

const SOURCE_META: Record<
  string,
  { short: string; label: string; style: string; format: (r: TitleRating) => string }
> = {
  imdb_rating: {
    short: 'IMDb',
    label: 'IMDb',
    style: 'bg-amber-400/15 text-amber-300 border-amber-400/30',
    format: (r) => r.raw_score.toFixed(1),
  },
  rt_critics: {
    short: 'RT Crít.',
    label: 'Rotten Tomatoes (Críticos)',
    style: 'bg-red-500/15 text-red-300 border-red-500/30',
    format: (r) => `${Math.round(r.raw_score)}%`,
  },
  rt_audience: {
    short: 'RT Púb.',
    label: 'Rotten Tomatoes (Audiência)',
    style: 'bg-orange-500/15 text-orange-300 border-orange-500/30',
    format: (r) => `${Math.round(r.raw_score)}%`,
  },
  metacritic: {
    short: 'Meta',
    label: 'Metacritic',
    style: 'bg-lime-500/15 text-lime-300 border-lime-500/30',
    format: (r) => `${Math.round(r.raw_score)}`,
  },
  letterboxd: {
    short: 'LB',
    label: 'Letterboxd',
    style: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
    format: (r) => `${r.raw_score.toFixed(1)}★`,
  },
  tmdb_rating: {
    short: 'TMDb',
    label: 'TMDb',
    style: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
    format: (r) => r.raw_score.toFixed(1),
  },
  trakt_rating: {
    short: 'Trakt',
    label: 'Trakt',
    style: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
    format: (r) => r.raw_score.toFixed(1),
  },
};

const DISPLAY_ORDER = [
  'imdb_rating',
  'rt_critics',
  'rt_audience',
  'metacritic',
  'letterboxd',
  'tmdb_rating',
  'trakt_rating',
];

export const RatingBadges: React.FC<{ ratings: TitleRating[]; compact?: boolean }> = ({
  ratings,
  compact = false,
}) => {
  const sorted = [...ratings].sort(
    (a, b) => DISPLAY_ORDER.indexOf(a.source_code) - DISPLAY_ORDER.indexOf(b.source_code)
  );

  if (sorted.length === 0) {
    return <span className="text-xs text-slate-500">Sem notas extras</span>;
  }

  return (
    <div className="flex flex-wrap gap-1.5">
      {sorted.map((rating) => {
        const meta = SOURCE_META[rating.source_code] ?? {
          short: rating.source_code,
          label: rating.source_code,
          style: 'bg-slate-700/50 text-slate-200 border-slate-600',
          format: (r: TitleRating) => r.raw_score.toFixed(1),
        };
        return (
          <span
            key={rating.source_code}
            title={`${meta.label}: ${meta.format(rating)}${
              rating.vote_count ? ` (${rating.vote_count.toLocaleString('pt-BR')} votos)` : ''
            }`}
            className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-[11px] font-medium ${meta.style}`}
          >
            <span className="opacity-80">{compact ? meta.short : meta.short}</span>
            <span className="font-bold">{meta.format(rating)}</span>
          </span>
        );
      })}
    </div>
  );
};
