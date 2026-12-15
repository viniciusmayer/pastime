import React from 'react';
import { Clapperboard, LogOut, ShieldCheck, SlidersHorizontal, Sparkles } from 'lucide-react';
import type { User } from '../types';

export type PageKey = 'watchlist' | 'ranking' | 'admin';

interface LayoutProps {
  user: User;
  activePage: PageKey;
  onNavigate: (page: PageKey) => void;
  onLogout: () => void;
  children: React.ReactNode;
}

export const Layout: React.FC<LayoutProps> = ({
  user,
  activePage,
  onNavigate,
  onLogout,
  children,
}) => {
  const navItems: { key: PageKey; label: string; icon: React.ReactNode; adminOnly?: boolean }[] = [
    { key: 'watchlist', label: 'O que Assistir', icon: <Sparkles className="w-4 h-4" /> },
    { key: 'ranking', label: 'Meus Critérios', icon: <SlidersHorizontal className="w-4 h-4" /> },
    {
      key: 'admin',
      label: 'Fontes & Cronjobs',
      icon: <ShieldCheck className="w-4 h-4" />,
      adminOnly: true,
    },
  ];

  return (
    <div className="min-h-screen bg-cinema-bg text-slate-100 flex flex-col">
      <header className="sticky top-0 z-30 border-b border-cinema-border bg-cinema-bg/90 backdrop-blur-md">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-4">
          <div className="flex items-center gap-6">
            <button
              onClick={() => onNavigate('watchlist')}
              className="flex items-center gap-2.5 text-left group"
            >
              <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-amber-400 to-orange-500 flex items-center justify-center text-slate-950 shadow-lg shadow-amber-500/20">
                <Clapperboard className="w-5 h-5" />
              </div>
              <div>
                <span className="font-bold text-lg tracking-tight text-white">IMDBSurfer</span>
                <span className="ml-1.5 text-[10px] font-semibold uppercase tracking-wider px-1.5 py-0.5 rounded bg-amber-400/15 text-amber-300 border border-amber-400/30">
                  v2
                </span>
              </div>
            </button>

            <nav className="hidden md:flex items-center gap-1">
              {navItems
                .filter((item) => !item.adminOnly || user.role === 'admin')
                .map((item) => {
                  const active = activePage === item.key;
                  return (
                    <button
                      key={item.key}
                      onClick={() => onNavigate(item.key)}
                      className={`flex items-center gap-2 px-3.5 py-2 rounded-lg text-sm font-medium transition ${
                        active
                          ? 'bg-amber-400/15 text-amber-300 border border-amber-400/30'
                          : 'text-slate-300 hover:text-white hover:bg-cinema-elevated'
                      }`}
                    >
                      {item.icon}
                      {item.label}
                    </button>
                  );
                })}
            </nav>
          </div>

          <div className="flex items-center gap-3">
            <div className="flex items-center gap-2.5">
              {user.avatar_url ? (
                <img
                  src={user.avatar_url}
                  alt={user.name || user.email}
                  className="w-8 h-8 rounded-full border border-cinema-border"
                />
              ) : (
                <div className="w-8 h-8 rounded-full bg-indigo-500/25 border border-indigo-400/40 flex items-center justify-center text-xs font-bold text-indigo-200 uppercase">
                  {(user.name || user.email).slice(0, 2)}
                </div>
              )}
              <div className="hidden sm:block text-right leading-tight">
                <div className="text-sm font-medium text-white flex items-center gap-1.5 justify-end">
                  <span>{user.name || user.email}</span>
                  {user.role === 'admin' && (
                    <span className="text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 font-semibold uppercase">
                      Admin
                    </span>
                  )}
                </div>
                <div className="text-xs text-slate-400">{user.email}</div>
              </div>
            </div>

            <button
              onClick={onLogout}
              title="Sair"
              className="p-2 rounded-lg text-slate-400 hover:text-white hover:bg-cinema-elevated border border-transparent hover:border-cinema-border transition"
            >
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Mobile Nav */}
        <div className="md:hidden border-t border-cinema-border px-4 py-2 flex gap-1 overflow-x-auto">
          {navItems
            .filter((item) => !item.adminOnly || user.role === 'admin')
            .map((item) => {
              const active = activePage === item.key;
              return (
                <button
                  key={item.key}
                  onClick={() => onNavigate(item.key)}
                  className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium whitespace-nowrap ${
                    active
                      ? 'bg-amber-400/15 text-amber-300 border border-amber-400/30'
                      : 'text-slate-300 bg-cinema-card'
                  }`}
                >
                  {item.icon}
                  {item.label}
                </button>
              );
            })}
        </div>
      </header>

      <main className="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 py-6">{children}</main>
    </div>
  );
};
