import { lazy, Suspense } from 'react';
import { Navigate } from 'react-router-dom';
import { LoadingSpinner } from './components/ui/LoadingSpinner';
import { useAuth } from './stores/auth';

// App pages are code-split so the login screen doesn't download React Flow,
// Recharts, etc. Auth pages stay eager for a fast first paint.
export const Dashboard = lazy(() => import('./pages/dashboard/Dashboard'));
export const Topology = lazy(() => import('./pages/topology/Topology'));
export const IPAM = lazy(() => import('./pages/ipam/IPAM'));
export const Monitoring = lazy(() => import('./pages/monitoring/Monitoring'));
export const Security = lazy(() => import('./pages/security/Security'));
export const Diagnostics = lazy(() => import('./pages/diagnostics/Diagnostics'));
export const AIAssistant = lazy(() => import('./pages/ai/AIAssistant'));
export const Automation = lazy(() => import('./pages/automation/Automation'));
export const Simulation = lazy(() => import('./pages/simulation/Simulation'));
export const Cloud = lazy(() => import('./pages/cloud/Cloud'));
export const Settings = lazy(() => import('./pages/settings/Settings'));

export const ProtectedRoute = ({ children }: { children: React.ReactNode }) => {
  const { isAuthenticated, isLoading } = useAuth();
  
  if (isLoading) {
    return (
      <div className="flex h-screen items-center justify-center">
        <LoadingSpinner size="lg" />
      </div>
    );
  }
  
  if (!isAuthenticated) {
    return <Navigate to="/login" replace />;
  }

  return (
    <Suspense
      fallback={
        <div className="flex h-64 items-center justify-center">
          <LoadingSpinner size="lg" />
        </div>
      }
    >
      {children}
    </Suspense>
  );
};

export const PublicRoute = ({ children }: { children: React.ReactNode }) => {
  const { isAuthenticated, isLoading } = useAuth();
  
  if (isLoading) {
    return (
      <div className="flex h-screen items-center justify-center">
        <LoadingSpinner size="lg" />
      </div>
    );
  }
  
  if (isAuthenticated) {
    return <Navigate to="/" replace />;
  }
  
  return <>{children}</>;
};

