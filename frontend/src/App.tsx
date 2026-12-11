import React, { Suspense, lazy, useCallback, useEffect, useState } from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import { api, AuthStatus } from './api/client';
import { Layout } from './components/Layout';
import { AppDialogHost } from './components/AppDialogHost';
import { ToastHost } from './components/ToastHost';
import { LoginPage } from './features/auth/LoginPage';

// Route-level code splitting so @xyflow/react and heavy feature pages load on demand
const PipelinesPage = lazy(() =>
  import('./features/pipelines/PipelinesPage').then((m) => ({ default: m.PipelinesPage })),
);
const PipelineDagEditor = lazy(() =>
  import('./features/pipelines/PipelineDagEditor').then((m) => ({ default: m.PipelineDagEditor })),
);
const PlaygroundPage = lazy(() =>
  import('./features/playground/PlaygroundPage').then((m) => ({ default: m.PlaygroundPage })),
);
const KnowledgeBasesPage = lazy(() =>
  import('./features/knowledgeBases/KnowledgeBasesPage').then((m) => ({ default: m.KnowledgeBasesPage })),
);
const ProvidersPage = lazy(() =>
  import('./features/providers/ProvidersPage').then((m) => ({ default: m.ProvidersPage })),
);
const ApiKeysPage = lazy(() =>
  import('./features/apiKeys/ApiKeysPage').then((m) => ({ default: m.ApiKeysPage })),
);
const RunsPage = lazy(() =>
  import('./features/runs/RunsPage').then((m) => ({ default: m.RunsPage })),
);

const PageLoader: React.FC = () => (
  <div className="flex-1 h-full min-h-[240px] flex items-center justify-center bg-[#F7F5F0]">
    <div className="w-9 h-9 rounded-2xl bg-[#21201E] flex items-center justify-center text-xs font-bold text-[#F7945E] animate-pulse shadow-card">
      OP
    </div>
  </div>
);

export default function App() {
  const [authStatus, setAuthStatus] = useState<AuthStatus | null>(null);

  const refreshAuthStatus = useCallback(async () => {
    try {
      const { data } = await api.get<AuthStatus>('/api/v1/auth/status');
      setAuthStatus(data);
    } catch {
      setAuthStatus({ configured: true, authenticated: false, managed_by_env: false });
    }
  }, []);

  useEffect(() => {
    refreshAuthStatus();
    const onAuthRequired = () => {
      setAuthStatus((prev) => ({
        configured: prev?.configured ?? true,
        authenticated: false,
        managed_by_env: prev?.managed_by_env ?? false,
      }));
    };
    window.addEventListener('openpipe:auth-required', onAuthRequired);
    window.addEventListener('openpipe:logged-out', onAuthRequired);
    return () => {
      window.removeEventListener('openpipe:auth-required', onAuthRequired);
      window.removeEventListener('openpipe:logged-out', onAuthRequired);
    };
  }, [refreshAuthStatus]);

  if (authStatus === null) {
    return (
      <div className="min-h-[100dvh] w-screen bg-[#F7F5F0] flex items-center justify-center">
        <div className="w-10 h-10 rounded-2xl bg-[#21201E] flex items-center justify-center text-sm font-bold text-[#F7945E] animate-pulse">
          OP
        </div>
      </div>
    );
  }

  if (!authStatus.authenticated) {
    return (
      <>
        <LoginPage configured={authStatus.configured} onAuthenticated={setAuthStatus} />
        <AppDialogHost />
        <ToastHost />
      </>
    );
  }

  return (
    <>
      <Suspense fallback={<PageLoader />}>
        <Routes>
          <Route path="/pipelines/:id/dag" element={<PipelineDagEditor />} />
          <Route element={<Layout />}>
            <Route path="/" element={<Navigate to="/pipelines" replace />} />
            <Route path="/pipelines" element={<PipelinesPage />} />
            <Route path="/playground" element={<PlaygroundPage />} />
            <Route path="/knowledge-bases" element={<KnowledgeBasesPage />} />
            <Route path="/providers" element={<ProvidersPage />} />
            <Route path="/api-keys" element={<ApiKeysPage />} />
            <Route path="/runs" element={<RunsPage />} />
          </Route>
        </Routes>
      </Suspense>
      <AppDialogHost />
      <ToastHost />
    </>
  );
}
