import { useQuery } from '@tanstack/react-query';
import { Badge, Card, LoadingSpinner } from '../../components/ui';
import { api } from '../../api/client';

/** Open alerts grouped into incidents by network topology, with a suggested root cause. */
export function IncidentsPanel() {
  const { data, isLoading } = useQuery({ queryKey: ['incidents'], queryFn: () => api.getIncidents(), refetchInterval: 15000 });
  if (isLoading) return <LoadingSpinner />;
  const incidents = data?.incidents ?? [];
  if (incidents.length === 0) return <Card>No open incidents. Alerts that are related by topology are grouped here.</Card>;
  return (
    <div className="space-y-3">
      {incidents.map((incident) => (
        <Card key={incident.id}>
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Badge variant={incident.severity === 'critical' ? 'danger' : incident.severity === 'warning' ? 'warning' : 'info'}>
                {incident.severity}
              </Badge>
              <span className="font-medium text-dark-900">
                {incident.node_count} device{incident.node_count === 1 ? '' : 's'}, {incident.alert_count} alert
                {incident.alert_count === 1 ? '' : 's'}
              </span>
            </div>
            <span className="text-xs text-dark-600">since {new Date(incident.started_at).toLocaleString()}</span>
          </div>
          {incident.root_cause_candidate && (
            <p className="mt-2 text-sm">
              Likely root cause: <strong>{incident.root_cause_candidate.name}</strong> ({incident.root_cause_candidate.reason})
            </p>
          )}
          <p className="mt-1 text-sm text-dark-700">Affected: {incident.nodes.map((node) => node.name).join(', ') || '-'}</p>
        </Card>
      ))}
    </div>
  );
}
