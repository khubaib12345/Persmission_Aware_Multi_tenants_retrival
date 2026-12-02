import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "./components/AppShell";
import { AmbientField } from "./components/scene/AmbientField";
import { AuthProvider, useAuth } from "./lib/auth";
import { AuditPage } from "./pages/Audit";
import { ChatPage } from "./pages/Chat";
import { DeveloperPage } from "./pages/Developer";
import { EvaluationPage } from "./pages/Evaluation";
import { KnowledgePage } from "./pages/Knowledge";
import { LoginPage } from "./pages/Login";
import { OverviewPage } from "./pages/Overview";
import { PeoplePage } from "./pages/People";
import { PermissionsPage } from "./pages/Permissions";
import { SystemPage } from "./pages/System";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
      staleTime: 15_000,
    },
  },
});

function Protected() {
  const { token, loading, me } = useAuth();

  if (loading) {
    return (
      <div className="relative z-10 grid min-h-screen place-items-center text-ink-muted">
        <div className="flex items-center gap-2 text-[12.5px]">
          <Loader2 size={16} className="animate-spin" /> Restoring session…
        </div>
      </div>
    );
  }
  if (!token || !me) return <Navigate to="/login" replace />;

  return (
    <AppShell>
      <Routes>
        <Route path="/" element={<OverviewPage />} />
        <Route path="/chat" element={<ChatPage />} />
        <Route path="/knowledge" element={<KnowledgePage />} />
        <Route path="/people" element={<PeoplePage />} />
        <Route path="/permissions" element={<PermissionsPage />} />
        <Route path="/audit" element={<AuditPage />} />
        <Route path="/evaluation" element={<EvaluationPage />} />
        <Route path="/system" element={<SystemPage />} />
        <Route path="/developer" element={<DeveloperPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AppShell>
  );
}

function LoginRoute() {
  const { token, loading } = useAuth();
  if (loading) return null;
  if (token) return <Navigate to="/" replace />;
  return <LoginPage />;
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <BrowserRouter>
          <AmbientField />
          <Routes>
            <Route path="/login" element={<LoginRoute />} />
            <Route path="*" element={<Protected />} />
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </QueryClientProvider>
  );
}
