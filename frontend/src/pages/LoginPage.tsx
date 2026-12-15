import React, { useState } from 'react';
import { Clapperboard, LogIn, ShieldCheck, Sparkles, SlidersHorizontal } from 'lucide-react';
import { api } from '../api/client';
import type { User } from '../types';

interface LoginPageProps {
  googleOAuthEnabled: boolean;
  devAuthBypass: boolean;
  onAuthenticated: (user: User) => void;
}

export const LoginPage: React.FC<LoginPageProps> = ({
  googleOAuthEnabled,
  devAuthBypass,
  onAuthenticated,
}) => {
  const [devEmail, setDevEmail] = useState('viniciusmayer@gmail.com');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleDevLogin = async (email: string) => {
    setLoading(true);
    setError(null);
    try {
      const user = await api.devLogin(email);
      onAuthenticated(user);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao autenticar');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-cinema-bg flex items-center justify-center p-4">
      <div className="w-full max-w-md space-y-6">
        <div className="text-center space-y-3">
          <div className="w-14 h-14 mx-auto rounded-2xl bg-gradient-to-br from-amber-400 to-orange-500 flex items-center justify-center text-slate-950 shadow-xl shadow-amber-500/20">
            <Clapperboard className="w-8 h-8" />
          </div>
          <h1 className="text-3xl font-bold tracking-tight text-white">IMDBSurfer v2</h1>
          <p className="text-sm text-slate-400">
            Agregue notas do IMDb, Rotten Tomatoes, Metacritic, Letterboxd, TMDb e Trakt e monte o
            seu ranking personalizado do que assistir.
          </p>
        </div>

        <div className="rounded-2xl bg-cinema-card border border-cinema-border p-6 space-y-5 shadow-2xl">
          <div className="grid grid-cols-3 gap-2 text-center text-xs">
            <div className="p-2.5 rounded-xl bg-cinema-elevated/70 border border-cinema-border">
              <Sparkles className="w-4 h-4 mx-auto mb-1 text-amber-400" />
              <span className="text-slate-300">Multi-fonte</span>
            </div>
            <div className="p-2.5 rounded-xl bg-cinema-elevated/70 border border-cinema-border">
              <SlidersHorizontal className="w-4 h-4 mx-auto mb-1 text-sky-400" />
              <span className="text-slate-300">Pesos próprios</span>
            </div>
            <div className="p-2.5 rounded-xl bg-cinema-elevated/70 border border-cinema-border">
              <ShieldCheck className="w-4 h-4 mx-auto mb-1 text-emerald-400" />
              <span className="text-slate-300">Cron Admin</span>
            </div>
          </div>

          <a
            href="/api/auth/google/login"
            className={`w-full flex items-center justify-center gap-3 px-4 py-3 rounded-xl font-semibold text-sm transition ${
              googleOAuthEnabled
                ? 'bg-white text-slate-900 hover:bg-slate-100 shadow-lg'
                : 'bg-slate-800 text-slate-400 cursor-not-allowed pointer-events-none border border-slate-700'
            }`}
          >
            <svg className="w-5 h-5" viewBox="0 0 24 24">
              <path
                fill="#4285F4"
                d="M23.745 12.27c0-.79-.07-1.54-.19-2.27h-11.3v4.51h6.47c-.29 1.48-1.14 2.73-2.4 3.58v3h3.86c2.26-2.09 3.56-5.17 3.56-8.82z"
              />
              <path
                fill="#34A853"
                d="M12.255 24c3.24 0 5.95-1.08 7.93-2.91l-3.86-3c-1.08.72-2.45 1.16-4.07 1.16-3.13 0-5.78-2.11-6.73-4.96h-3.98v3.09C3.515 21.3 7.565 24 12.255 24z"
              />
              <path
                fill="#FBBC05"
                d="M5.525 14.29c-.25-.72-.38-1.49-.38-2.29s.14-1.57.38-2.29V6.62h-3.98a11.86 11.86 0 000 10.76l3.98-3.09z"
              />
              <path
                fill="#EA4335"
                d="M12.255 4.75c1.77 0 3.35.61 4.6 1.8l3.42-3.42C18.205 1.19 15.495 0 12.255 0c-4.69 0-8.74 2.7-10.71 6.62l3.98 3.09c.95-2.85 3.6-4.96 6.73-4.96z"
              />
            </svg>
            Entrar com conta Google
          </a>

          {!googleOAuthEnabled && (
            <p className="text-xs text-amber-300/90 bg-amber-500/10 border border-amber-500/25 rounded-lg p-2.5 text-center">
              Configure <code className="font-mono">GOOGLE_CLIENT_ID</code> e{' '}
              <code className="font-mono">GOOGLE_CLIENT_SECRET</code> no <code className="font-mono">.env</code> para habilitar o login Google.
            </p>
          )}

          {devAuthBypass && (
            <div className="pt-4 border-t border-cinema-border space-y-3">
              <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Acesso Rápido (Modo Desenvolvimento Local)
              </div>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  handleDevLogin(devEmail);
                }}
                className="flex gap-2"
              >
                <input
                  type="email"
                  required
                  value={devEmail}
                  onChange={(e) => setDevEmail(e.target.value)}
                  placeholder="seu@email.com"
                  className="flex-1 px-3 py-2 rounded-xl bg-cinema-elevated border border-cinema-border text-sm text-white focus:outline-none focus:border-amber-400"
                />
                <button
                  type="submit"
                  disabled={loading}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-amber-400 text-slate-950 font-semibold text-sm hover:bg-amber-300 disabled:opacity-50"
                >
                  <LogIn className="w-4 h-4" />
                  Entrar
                </button>
              </form>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => handleDevLogin('viniciusmayer@gmail.com')}
                  className="text-xs px-2.5 py-1 rounded-lg bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 hover:bg-emerald-500/25"
                >
                  Entrar como Admin (viniciusmayer@gmail.com)
                </button>
                <button
                  type="button"
                  onClick={() => handleDevLogin('convidado@imdbsurfer.local')}
                  className="text-xs px-2.5 py-1 rounded-lg bg-cinema-elevated text-slate-300 border border-cinema-border hover:border-slate-500"
                >
                  Testar como Usuário Comum
                </button>
              </div>
            </div>
          )}

          {error && (
            <div className="p-3 rounded-xl bg-rose-500/15 border border-rose-500/30 text-xs text-rose-300">
              {error}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
