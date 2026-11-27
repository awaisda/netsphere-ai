import { lazy, Suspense } from 'react';
import { createBrowserRouter, Navigate } from 'react-router-dom';
import Layout from './layout/Layout';
import Login from './pages/auth/Login';
import Register from './pages/auth/Register';
import MFAVerify from './pages/auth/MFAVerify';
// App pages are code-split so the login screen doesn't download React Flow,
// Recharts, etc. Auth pages stay eager for a fast first paint.
const Dashboard = lazy(() => import('./pages/dashboard/Dashboard'));
const Topology = lazy(() => import('./pages/topology/Topology'));
const IPAM = lazy(() => import('./pages/ipam/IPAM'));
const Monitoring = lazy(() => import('./pages/monitoring/Monitoring'));
const Security = lazy(() => import('./pages/security/Security'));
const Diagnostics = lazy(() => import('./pages/diagnostics/Diagnostics'));
const AIAssistant = lazy(() => import('./pages/ai/AIAssistant'));
const Automation = lazy(() => import('./pages/automation/Automation'));
const Simulation = lazy(() => import('./pages/simulation/Simulation'));
const Cloud = lazy(() => import('./pages/cloud/Cloud'));
const Settings = lazy(() => import('./pages/settings/Settings'));
import { LoadingSpinner } from './components/ui/LoadingSpinner';
import { useAuth } from './stores/auth';

const ProtectedRoute = ({ children }: { children: React.ReactNode }) => {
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

const PublicRoute = ({ children }: { children: React.ReactNode }) => {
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

export const router = createBrowserRouter([
  {
    path: '/',
    element: <Layout />,
    children: [
      {
        index: true,
        element: (
          <ProtectedRoute>
            <Dashboard />
          </ProtectedRoute>
        ),
      },
      {
        path: 'topology',
        element: (
          <ProtectedRoute>
            <Topology />
          </ProtectedRoute>
        ),
      },
      {
        path: 'ipam',
        element: (
          <ProtectedRoute>
            <IPAM />
          </ProtectedRoute>
        ),
      },
      {
        path: 'monitoring',
        element: (
          <ProtectedRoute>
            <Monitoring />
          </ProtectedRoute>
        ),
      },
      {
        path: 'security',
        element: (
          <ProtectedRoute>
            <Security />
          </ProtectedRoute>
        ),
      },
      {
        path: 'diagnostics',
        element: (
          <ProtectedRoute>
            <Diagnostics />
          </ProtectedRoute>
        ),
      },
      {
        path: 'ai',
        element: (
          <ProtectedRoute>
            <AIAssistant />
          </ProtectedRoute>
        ),
      },
      {
        path: 'automation',
        element: (
          <ProtectedRoute>
            <Automation />
          </ProtectedRoute>
        ),
      },
      {
        path: 'simulation',
        element: (
          <ProtectedRoute>
            <Simulation />
          </ProtectedRoute>
        ),
      },
      {
        path: 'cloud',
        element: (
          <ProtectedRoute>
            <Cloud />
          </ProtectedRoute>
        ),
      },
      {
        path: 'settings',
        element: (
          <ProtectedRoute>
            <Settings />
          </ProtectedRoute>
        ),
      },
    ],
  },
  {
    path: '/login',
    element: <PublicRoute><Login /></PublicRoute>,
  },
  {
    path: '/register',
    element: <PublicRoute><Register /></PublicRoute>,
  },
  {
    path: '/mfa/verify',
    element: <PublicRoute><MFAVerify /></PublicRoute>,
  },
]);