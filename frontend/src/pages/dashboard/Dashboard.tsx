import { useQuery } from '@tanstack/react-query';
import { Server, AlertTriangle, Network, TrendingUp, Activity } from 'lucide-react';
import { Card, Badge, SkeletonCard } from '../../components/ui';
import { api } from '../../api/client';
import { clsx } from 'clsx';
import { OnboardingCard } from './OnboardingCard';

function StatCard({ title, value, icon: Icon, color, trend }: { title: string; value: number | string; icon: React.ComponentType<{ className?: string }>; color: 'primary' | 'success' | 'warning' | 'danger' | 'info'; trend?: string }) {
  const colors = {
    primary: 'bg-primary-50 text-primary-700 border-primary-200',
    success: 'bg-green-50 text-green-700 border-green-200',
    warning: 'bg-yellow-50 text-yellow-700 border-yellow-200',
    danger: 'bg-red-50 text-red-700 border-red-200',
    info: 'bg-blue-50 text-blue-700 border-blue-200',
  };

  return (
    <Card className="relative overflow-hidden">
      <div className="flex items-start justify-between">
        <div>
          <p className="text-sm font-medium text-dark-500">{title}</p>
          <p className="mt-1 text-3xl font-bold text-dark-900">{value}</p>
          {trend && (
            <p className="mt-1 text-sm text-green-600 flex items-center gap-1">
              <TrendingUp className="w-4 h-4" />
              {trend}
            </p>
          )}
        </div>
        <div className={clsx('p-3 rounded-xl', colors[color])}>
          <Icon className="w-6 h-6" />
        </div>
      </div>
    </Card>
  );
}

export default function Dashboard() {
  const { data: topologySummary, isLoading: topologyLoading } = useQuery({
    queryKey: ['topology', 'summary'],
    queryFn: () => api.getTopologySummary(),
  });

  const { data: alerts, isLoading: alertsLoading } = useQuery({
    queryKey: ['alerts', 'recent'],
    queryFn: () => api.getAlerts({ page_size: 5, status: ['firing'] }),
  });

  const { data: securityAlerts, isLoading: securityLoading } = useQuery({
    queryKey: ['security-alerts', 'recent'],
    queryFn: () => api.getSecurityAlerts({ page_size: 5, status: ['open', 'investigating'] }),
  });

  const isLoading = topologyLoading || alertsLoading || securityLoading;

  if (isLoading) {
    return (
      <div className="space-y-6">
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
          {Array.from({ length: 6 }).map((_, i) => <SkeletonCard key={i} />)}
        </div>
        <div className="grid gap-6 lg:grid-cols-2">
          <SkeletonCard />
          <SkeletonCard />
        </div>
      </div>
    );
  }

  const stats = topologySummary || {
    total_nodes: 0,
    online_nodes: 0,
    offline_nodes: 0,
    degraded_nodes: 0,
    total_connections: 0,
    up_connections: 0,
    down_connections: 0,
  };

  const alertStats = alerts?.items || [];
  const criticalAlerts = alertStats.filter(a => a.severity === 'critical').length;
  const warningAlerts = alertStats.filter(a => a.severity === 'warning').length;

  return (
    <div className="space-y-6">
      <OnboardingCard />
      {/* Stats Grid */}
      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
        <StatCard title="Total Devices" value={stats.total_nodes} icon={Server} color="primary" />
        <StatCard title="Online" value={stats.online_nodes} icon={Activity} color="success" />
        <StatCard title="Offline" value={stats.offline_nodes} icon={Server} color="danger" />
        <StatCard title="Degraded" value={stats.degraded_nodes} icon={AlertTriangle} color="warning" />
        <StatCard title="Connections" value={stats.total_connections} icon={Network} color="info" />
        <StatCard title="Active Alerts" value={criticalAlerts + warningAlerts} icon={AlertTriangle} color="warning" />
      </div>

      {/* Recent Alerts & Security Alerts */}
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-lg font-semibold text-dark-900">Recent Alerts</h2>
            <span className="text-sm text-dark-500">{alerts?.items.length || 0} firing</span>
          </div>
          <div className="space-y-3 max-h-96 overflow-y-auto">
            {(alerts?.items || []).length === 0 ? (
              <div className="text-center py-8 text-dark-500">No active alerts</div>
            ) : (
              alerts?.items.map((alert) => (
                <div key={alert.id} className="flex items-start gap-3 p-3 rounded-lg bg-dark-50 border border-dark-200">
                  <Badge variant={alert.severity === 'critical' ? 'danger' : alert.severity === 'warning' ? 'warning' : 'info'}>
                    {alert.severity}
                  </Badge>
                  <div className="flex-1 min-w-0">
                    <p className="text-sm font-medium text-dark-900">{alert.metric_name}</p>
                    <p className="text-xs text-dark-500">Current: {alert.current_value} | Threshold: {alert.threshold}</p>
                    <p className="text-xs text-dark-400 mt-1">{new Date(alert.starts_at).toLocaleString()}</p>
                  </div>
                </div>
              ))
            )}
          </div>
        </Card>

        <Card>
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-lg font-semibold text-dark-900">Security Alerts</h2>
            <span className="text-sm text-dark-500">{securityAlerts?.items.length || 0} open</span>
          </div>
          <div className="space-y-3 max-h-96 overflow-y-auto">
            {(securityAlerts?.items || []).length === 0 ? (
              <div className="text-center py-8 text-dark-500">No open security alerts</div>
            ) : (
              securityAlerts?.items.map((alert) => (
                <div key={alert.id} className="flex items-start gap-3 p-3 rounded-lg bg-dark-50 border border-dark-200">
                  <Badge variant={alert.severity === 'critical' ? 'danger' : alert.severity === 'high' ? 'warning' : 'info'}>
                    {alert.severity}
                  </Badge>
                  <div className="flex-1 min-w-0">
                    <p className="text-sm font-medium text-dark-900">{alert.title}</p>
                    <p className="text-xs text-dark-500 mt-1">{alert.description?.substring(0, 100)}...</p>
                    <p className="text-xs text-dark-400 mt-1">{new Date(alert.created_at).toLocaleString()}</p>
                  </div>
                </div>
              ))
            )}
          </div>
        </Card>
      </div>

      {/* Quick Actions */}
      <Card>
        <h2 className="text-lg font-semibold text-dark-900 mb-4">Quick Actions</h2>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <a href="/topology" className="flex items-center gap-3 p-4 rounded-lg border border-dark-200 hover:bg-dark-50 transition-colors">
            <div className="w-10 h-10 rounded-lg bg-primary-100 flex items-center justify-center">
              <Network className="w-5 h-5 text-primary-600" />
            </div>
            <div>
              <p className="font-medium text-dark-900">View Topology</p>
              <p className="text-sm text-dark-500">Explore network map</p>
            </div>
          </a>
          <a href="/ipam" className="flex items-center gap-3 p-4 rounded-lg border border-dark-200 hover:bg-dark-50 transition-colors">
            <div className="w-10 h-10 rounded-lg bg-green-100 flex items-center justify-center">
              <Server className="w-5 h-5 text-green-600" />
            </div>
            <div>
              <p className="font-medium text-dark-900">Manage IPAM</p>
              <p className="text-sm text-dark-500">Networks & subnets</p>
            </div>
          </a>
          <a href="/diagnostics" className="flex items-center gap-3 p-4 rounded-lg border border-dark-200 hover:bg-dark-50 transition-colors">
            <div className="w-10 h-10 rounded-lg bg-yellow-100 flex items-center justify-center">
              <Activity className="w-5 h-5 text-yellow-600" />
            </div>
            <div>
              <p className="font-medium text-dark-900">Run Diagnostics</p>
              <p className="text-sm text-dark-500">Troubleshoot issues</p>
            </div>
          </a>
          <a href="/ai" className="flex items-center gap-3 p-4 rounded-lg border border-dark-200 hover:bg-dark-50 transition-colors">
            <div className="w-10 h-10 rounded-lg bg-purple-100 flex items-center justify-center">
              <Activity className="w-5 h-5 text-purple-600" />
            </div>
            <div>
              <p className="font-medium text-dark-900">Ask AI Assistant</p>
              <p className="text-sm text-dark-500">Get network insights</p>
            </div>
          </a>
        </div>
      </Card>
    </div>
  );
}