import React from 'react';
import { ExternalLink, Trophy, X } from 'lucide-react';
import type { TitleItem } from '../types';
import { RatingBadges } from './RatingBadges';

const ATTR_LABELS: Record<string, string> = {
  imdb_rating: 'Nota IMDb',
  rt_critics: 'Rotten Tomatoes (Críticos)',
  rt_audience: 'Rotten Tomatoes (Audiência)',
  metacritic: 'Metacritic',
  letterboxd: 'Letterboxd',
  tmdb_rating: 'TMDb',
  trakt_rating: 'Trakt',
  votes: 'Volume de votos',
  awards: 'Premiações e indicações',
  release_year: 'Ano de lançamento',
  runtime_minutes: 'Duração',
};

const LEVEL_PT: Record<string, string> = {
  off: 'Desativado',
  low: 'Baixo (1x)',
  medium: 'Médio (2x)',
  high: 'Alto (3x)',
};

function safeExternalUrl(raw: string | null | undefined): string | null {
  if (!raw) return null;
  try {
    const parsed = new URL(raw);
    if (parsed.protocol === 'https:' || parsed.protocol === 'http:') {
      return parsed.href;
    }
    return null;
  } catch {
    return null;
  }
}

interface TitleDetailModalProps {
  title: TitleItem | null;
  onClose: () => void;
}

export const TitleDetailModal: React.FC<TitleDetailModalProps> = ({ title, onClose }) => {
  if (!title) return null;

  const displayTitle = title.pt_br_title || title.primary_title;
  const breakdownEntries = Object.entries(title.breakdown || {});

  return (
    <div
      className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-2xl max-h-[90vh] overflow-y-auto rounded-2xl bg-cinema-card border border-cinema-border shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="p-5 border-b border-cinema-border flex items-start justify-between gap-4">
          <div>
            <h2 className="text-xl font-bold text-white">{displayTitle}</h2>
            <p className="text-sm text-slate-400 mt-0.5">
              {title.primary_title} {title.release_year ? `(${title.release_year})` : ''} •{' '}
              <span className="font-mono text-xs">{title.imdb_id}</span>
            </p>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-cinema-elevated"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="p-5 space-y-5">
          {title.overview && <p className="text-sm text-slate-300 leading-relaxed">{title.overview}</p>}

          {(title.awards_summary || (title.awards_wins ?? 0) > 0 || (title.awards_nominations ?? 0) > 0) && (
            <div className="rounded-xl bg-amber-400/10 border border-amber-400/25 px-4 py-3 flex items-start gap-2.5">
              <Trophy className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
              <div className="text-xs text-amber-100 space-y-0.5">
                <div className="font-semibold text-amber-300">Premiações &amp; Indicações</div>
                <div>
                  {title.awards_summary ||
                    `${title.awards_wins ?? 0} prêmio(s) · ${title.awards_nominations ?? 0} indicação(ões)`}
                </div>
              </div>
            </div>
          )}

          <div>
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-2">
              Notas coletadas por fonte
            </h3>
            <RatingBadges ratings={title.ratings} />
          </div>

          {/* Score Breakdown */}
          <div className="rounded-xl bg-cinema-elevated/70 border border-cinema-border p-4">
            <div className="flex items-center justify-between mb-3">
              <h3 className="text-sm font-semibold text-white">
                Composição do seu Score Personalizado
              </h3>
              <span className="text-lg font-bold text-amber-300">
                {title.user_score !== null ? `${title.user_score.toFixed(2)} / 10` : '—'}
              </span>
            </div>

            {breakdownEntries.length === 0 ? (
              <p className="text-xs text-slate-400">
                Nenhum atributo configurado pontuou este título ainda.
              </p>
            ) : (
              <div className="space-y-2.5">
                {breakdownEntries.map(([key, item]) => (
                  <div key={key} className="space-y-1">
                    <div className="flex items-center justify-between text-xs">
                      <span className="text-slate-200 font-medium">
                        {ATTR_LABELS[key] || key}
                        <span className="ml-2 text-slate-400 font-normal">
                          Peso: {LEVEL_PT[item.level] || item.level}
                        </span>
                      </span>
                      <span className="font-mono font-semibold text-amber-300">
                        {item.normalized.toFixed(2)} / 10
                      </span>
                    </div>
                    <div className="h-1.5 rounded-full bg-slate-800 overflow-hidden">
                      <div
                        className="h-full rounded-full bg-gradient-to-r from-amber-400 to-orange-500"
                        style={{ width: `${Math.min(100, Math.max(0, item.normalized * 10))}%` }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* External Links */}
          <div className="flex flex-wrap gap-2 pt-1">
            <a
              href={`https://www.imdb.com/title/${encodeURIComponent(title.imdb_id)}/`}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-400/15 text-amber-300 border border-amber-400/30 text-xs font-medium hover:bg-amber-400/25"
            >
              Abrir no IMDb <ExternalLink className="w-3.5 h-3.5" />
            </a>
            {title.ratings
              .filter((r) => r.source_code !== 'imdb_rating' && safeExternalUrl(r.source_url))
              .map((r) => {
                const href = safeExternalUrl(r.source_url)!;
                return (
                  <a
                    key={r.source_code}
                    href={href}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cinema-elevated text-slate-200 border border-cinema-border text-xs font-medium hover:border-slate-500"
                  >
                    {ATTR_LABELS[r.source_code] || r.source_code}{' '}
                    <ExternalLink className="w-3.5 h-3.5" />
                  </a>
                );
              })}
          </div>
        </div>
      </div>
    </div>
  );
};
