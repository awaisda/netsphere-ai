import { createBrowserRouter } from 'react-router-dom';
import Layout from './layout/Layout';
import Login from './pages/auth/Login';
import Register from './pages/auth/Register';
import MFAVerify from './pages/auth/MFAVerify';
import {
  AIAssistant,
  Automation,
  Cloud,
  Dashboard,
  Diagnostics,
  IPAM,
  Monitoring,
  ProtectedRoute,
  PublicRoute,
  Security,
  Settings,
  Simulation,
  Topology,
} from './routeComponents';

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