import React, { useEffect, useState } from 'react';
import { api } from './api/client';
import type { AuthStatus, User } from './types';
import { Layout, type PageKey } from './components/Layout';
import { LoginPage } from './pages/LoginPage';
import { WatchListPage } from './pages/WatchListPage';
import { RankingConfigPage } from './pages/RankingConfigPage';
import { AdminJobsPage } from './pages/AdminJobsPage';

export const App: React.FC = () => {
  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [activePage, setActivePage] = useState<PageKey>('watchlist');

  const refreshAuth = async () => {
    try {
      const status = await api.getAuthStatus();
      setAuth(status);
    } catch {
      setAuth({
        authenticated: false,
        user: null,
        google_oauth_enabled: false,
        dev_auth_bypass: true,
      });
    }
  };

  useEffect(() => {
    refreshAuth();
  }, []);

  const handleAuthenticated = (user: User) => {
    setAuth((prev) => ({
      authenticated: true,
      user,
      google_oauth_enabled: prev?.google_oauth_enabled ?? false,
      dev_auth_bypass: prev?.dev_auth_bypass ?? true,
    }));
    setActivePage('watchlist');
  };

  const handleLogout = async () => {
    await api.logout();
    setAuth((prev) =>
      prev
        ? { ...prev, authenticated: false, user: null }
        : { authenticated: false, user: null, google_oauth_enabled: false, dev_auth_bypass: true }
    );
  };

  if (!auth) {
    return (
      <div className="min-h-screen bg-cinema-bg flex items-center justify-center text-slate-400 text-sm">
        Carregando pastime...
      </div>
    );
  }

  if (!auth.authenticated || !auth.user) {
    return (
      <LoginPage
        googleOAuthEnabled={auth.google_oauth_enabled}
        devAuthBypass={auth.dev_auth_bypass}
        onAuthenticated={handleAuthenticated}
      />
    );
  }

  const safePage: PageKey =
    activePage === 'admin' && auth.user.role !== 'admin' ? 'watchlist' : activePage;

  return (
    <Layout
      user={auth.user}
      activePage={safePage}
      onNavigate={setActivePage}
      onLogout={handleLogout}
    >
      {safePage === 'watchlist' && <WatchListPage user={auth.user} onNavigate={setActivePage} />}
      {safePage === 'ranking' && (
        <RankingConfigPage
          user={auth.user}
          onUserUpdated={(updatedUser) =>
            setAuth((prev) => (prev ? { ...prev, user: updatedUser } : prev))
          }
          onNavigate={setActivePage}
        />
      )}
      {safePage === 'admin' && auth.user.role === 'admin' && (
        <AdminJobsPage currentUser={auth.user} onNavigate={setActivePage} />
      )}
    </Layout>
  );
};

export default App;
