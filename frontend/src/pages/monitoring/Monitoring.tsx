import { Card, Button, Badge, Table, Pagination, Tabs, LoadingSpinner, Alert, Modal, Input, Select } from '../../components/ui';
import { Bell, Activity, HeartPulse, Plus, Trash2 } from 'lucide-react';
import { useMemo, useState } from 'react';
import { SyslogPanel } from './SyslogPanel';
import { IncidentsPanel } from './IncidentsPanel';
import { AlertingPanel } from './AlertingPanel';
import { ReportPanel } from './ReportPanel';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { api } from '../../api/client';
import { toast } from '../../stores/toast';
import { describeError, useAuth } from '../../stores/auth';
import type { AlertResponse, AlertRuleCreate, AlertRuleResponse, MetricDefinitionResponse, UUID } from '../../types/api';

const severityVariant = (severity: string) => (severity === 'critical' ? 'danger' : severity === 'warning' ? 'warning' : 'info');
const CONDITIONS: Record<AlertRuleCreate['condition'], string> = { gt: '>', gte: '≥', lt: '<', lte: '≤', eq: '=', neq: '≠' };
const SERIES_COLORS = ['#2563eb', '#16a34a', '#ea580c', '#9333ea', '#0891b2', '#dc2626'];

export default function Monitoring() {
  const queryClient = useQueryClient();
  const { hasPermission } = useAuth();
  const canWrite = hasPermission('monitoring', 'write');
  const [activeTab, setActiveTab] = useState('alerts');
  const [page, setPage] = useState(1);
  const [pageSize] = useState(20);
  const [showRule, setShowRule] = useState(false);

  const { data: alerts, isLoading: alertsLoading } = useQuery({
    queryKey: ['monitoring', 'alerts', page],
    queryFn: () => api.getAlerts({ page, page_size: pageSize }),
  });
  const { data: rules } = useQuery({ queryKey: ['monitoring', 'rules'], queryFn: () => api.getAlertRules() });
  const { data: definitions } = useQuery({ queryKey: ['monitoring', 'definitions'], queryFn: () => api.getMetricDefinitions() });
  const { data: topology } = useQuery({ queryKey: ['topology', {}], queryFn: () => api.getTopology() });
  const nodes = useMemo(() => topology?.nodes ?? [], [topology]);
  const nodeName = (id: UUID | null | undefined) => (id ? nodes.find((node) => node.id === id)?.name ?? id.slice(0, 8) : '-');

  const acknowledge = useMutation({
    mutationFn: (id: UUID) => api.acknowledgeAlert(id),
    onSuccess: () => {
      toast.success('Alert acknowledged');
      queryClient.invalidateQueries({ queryKey: ['monitoring', 'alerts'] });
      queryClient.invalidateQueries({ queryKey: ['alerts'] });
    },
    onError: (error) => toast.error('Acknowledge failed', describeError(error, 'Request failed')),
  });
  const deleteRule = useMutation({
    mutationFn: (id: UUID) => api.deleteAlertRule(id),
    onSuccess: () => {
      toast.success('Rule deleted');
      queryClient.invalidateQueries({ queryKey: ['monitoring', 'rules'] });
    },
    onError: (error) => toast.error('Delete failed', describeError(error, 'Request failed')),
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-dark-900">Monitoring & Alerts</h1>
          <p className="text-dark-600">Metrics, health scores, and alert management</p>
        </div>
        {canWrite && (
          <Button onClick={() => setShowRule(true)}>
            <Plus className="w-4 h-4" /> Create Alert Rule
          </Button>
        )}
      </div>

      <Tabs
        tabs={[
          { id: 'alerts', label: 'Alerts', icon: <Bell className="w-4 h-4" /> },
          { id: 'rules', label: 'Alert Rules', icon: <Bell className="w-4 h-4" /> },
          { id: 'metrics', label: 'Metrics', icon: <Activity className="w-4 h-4" /> },
          { id: 'health', label: 'Node Health', icon: <HeartPulse className="w-4 h-4" /> },
          { id: 'incidents', label: 'Incidents', icon: <Bell className="w-4 h-4" /> },
          { id: 'alerting', label: 'Alerting', icon: <Bell className="w-4 h-4" /> },
          { id: 'report', label: 'Report', icon: <Activity className="w-4 h-4" /> },
          { id: 'syslog', label: 'Syslog', icon: <Activity className="w-4 h-4" /> },
        ]}
        activeTab={activeTab}
        onChange={setActiveTab}
      />

      {activeTab === 'alerts' && (
        <Card>
          {alertsLoading ? (
            <LoadingSpinner />
          ) : (
            <>
              <Table<AlertResponse>
                columns={[
                  { key: 'metric_name', header: 'Metric', render: (row) => <span className="font-medium">{row.metric_name}</span> },
                  { key: 'node_id', header: 'Node', render: (row) => nodeName(row.node_id) },
                  { key: 'current_value', header: 'Value', render: (row) => `${row.current_value ?? '-'} / ${row.threshold ?? '-'}` },
                  { key: 'severity', header: 'Severity', render: (row) => <Badge variant={severityVariant(row.severity)}>{row.severity}</Badge> },
                  { key: 'status', header: 'Status', render: (row) => <Badge variant={row.status === 'firing' ? 'danger' : row.status === 'acknowledged' ? 'warning' : 'success'}>{row.status}</Badge> },
                  { key: 'starts_at', header: 'Started', render: (row) => new Date(row.starts_at).toLocaleString() },
                  {
                    key: 'actions',
                    header: '',
                    render: (row) =>
                      canWrite && row.status === 'firing' ? (
                        <Button variant="ghost" size="sm" onClick={() => acknowledge.mutate(row.id)}>Acknowledge</Button>
                      ) : null,
                  },
                ]}
                data={alerts?.items || []}
                keyField="id"
                emptyMessage="No alerts. Rules are evaluated every 5 minutes by the Celery beat scheduler, or on demand by an alert_generation automation job."
              />
              {alerts && alerts.pages > 1 && <Pagination currentPage={page} totalPages={alerts.pages} onPageChange={setPage} />}
            </>
          )}
        </Card>
      )}

      {activeTab === 'rules' && (
        <Card>
          <Table<AlertRuleResponse>
            columns={[
              { key: 'name', header: 'Name', render: (row) => <span className="font-medium">{row.name}</span> },
              { key: 'condition', header: 'Condition', render: (row) => <code className="text-sm">{row.metric_name} {CONDITIONS[row.condition as AlertRuleCreate['condition']] ?? row.condition} {row.threshold}</code> },
              { key: 'duration_seconds', header: 'For', render: (row) => `${row.duration_seconds}s` },
              { key: 'severity', header: 'Severity', render: (row) => <Badge variant={severityVariant(row.severity)}>{row.severity}</Badge> },
              { key: 'is_enabled', header: 'Enabled', render: (row) => <Badge variant={row.is_enabled ? 'success' : 'gray'}>{row.is_enabled ? 'Yes' : 'No'}</Badge> },
              {
                key: 'actions',
                header: '',
                render: (row) =>
                  canWrite ? (
                    <Button
                      variant="ghost"
                      size="sm"
                      className="text-red-600"
                      aria-label={`Delete ${row.name}`}
                      onClick={() => {
                        if (window.confirm(`Delete alert rule "${row.name}"?`)) deleteRule.mutate(row.id);
                      }}
                    >
                      <Trash2 className="w-4 h-4" />
                    </Button>
                  ) : null,
              },
            ]}
            data={rules || []}
            keyField="id"
            emptyMessage="No alert rules"
          />
        </Card>
      )}

      {activeTab === 'metrics' && <MetricsPanel nodes={nodes} definitions={definitions || []} />}

      {activeTab === 'health' && <HealthPanel nodes={nodes} />}

      {activeTab === 'incidents' && <IncidentsPanel />}

      {activeTab === 'alerting' && <AlertingPanel />}

      {activeTab === 'report' && <ReportPanel />}

      {activeTab === 'syslog' && <SyslogPanel />}

      {showRule && (
        <CreateRuleModal
          definitions={definitions || []}
          onClose={() => setShowRule(false)}
          onCreated={() => queryClient.invalidateQueries({ queryKey: ['monitoring', 'rules'] })}
        />
      )}
    </div>
  );
}

function MetricsPanel({ nodes, definitions }: { nodes: { id: UUID; name: string }[]; definitions: MetricDefinitionResponse[] }) {
  const [nodeId, setNodeId] = useState('');
  const [hours, setHours] = useState('1');
  const { data, isLoading, error } = useQuery({
    queryKey: ['monitoring', 'metrics', nodeId, hours],
    queryFn: () => {
      const end = new Date();
      const start = new Date(end.getTime() - Number(hours) * 3_600_000);
      return api.queryMetrics({ node_ids: nodeId ? [nodeId] : undefined, start: start.toISOString(), end: end.toISOString(), step: '1m' });
    },
  });

  // Recharts wants one row per timestamp with a column per series.
  const { rows, series } = useMemo(() => {
    const byTime = new Map<number, Record<string, number>>();
    const names: string[] = [];
    (data?.results ?? []).slice(0, SERIES_COLORS.length).forEach((result, index) => {
      const label = `${result.metric_name}${result.labels?.instance ? ` (${result.labels.instance})` : ''}` || `series-${index}`;
      names.push(label);
      result.values.forEach(([timestamp, value]) => {
        const time = Number(timestamp) * (Number(timestamp) < 1e12 ? 1000 : 1);
        const row = byTime.get(time) ?? { time };
        row[label] = Number(value);
        byTime.set(time, row);
      });
    });
    return { rows: [...byTime.values()].sort((a, b) => a.time - b.time), series: names };
  }, [data]);

  return (
    <div className="space-y-6">
      <Card>
        <div className="flex flex-col sm:flex-row gap-3 mb-4">
          <div className="sm:w-64">
            <Select label="Node" value={nodeId} onChange={(e) => setNodeId(e.target.value)} options={[{ value: '', label: 'All nodes' }, ...nodes.map((node) => ({ value: node.id, label: node.name }))]} />
          </div>
          <div className="sm:w-40">
            <Select label="Window" value={hours} onChange={(e) => setHours(e.target.value)} options={[{ value: '1', label: 'Last hour' }, { value: '6', label: 'Last 6 hours' }, { value: '24', label: 'Last 24 hours' }]} />
          </div>
        </div>
        {isLoading ? (
          <LoadingSpinner />
        ) : error ? (
          <Alert variant="danger"><p className="text-sm">{describeError(error, 'Metrics query failed')}</p></Alert>
        ) : rows.length === 0 ? (
          <p className="text-sm text-dark-500 py-10 text-center">
            No samples in this window. Metrics come from Prometheus (PROMETHEUS_URL) or the device_metrics table.
          </p>
        ) : (
          <div className="h-80">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={rows}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
                <XAxis dataKey="time" type="number" domain={['dataMin', 'dataMax']} tickFormatter={(t) => new Date(t).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })} />
                <YAxis />
                <Tooltip labelFormatter={(t) => new Date(Number(t)).toLocaleString()} />
                <Legend />
                {series.map((name, index) => (
                  <Line key={name} type="monotone" dataKey={name} stroke={SERIES_COLORS[index]} dot={false} strokeWidth={2} />
                ))}
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
      </Card>
      <Card>
        <h3 className="text-lg font-semibold mb-4">Metric Definitions</h3>
        <Table<MetricDefinitionResponse>
          columns={[
            { key: 'name', header: 'Name', render: (row) => <code className="text-sm">{row.name}</code> },
            { key: 'display_name', header: 'Display Name' },
            { key: 'unit', header: 'Unit' },
            { key: 'metric_type', header: 'Type', render: (row) => <Badge variant="info">{row.metric_type}</Badge> },
          ]}
          data={definitions}
          keyField="id"
          emptyMessage="No metric definitions"
        />
      </Card>
    </div>
  );
}

function HealthPanel({ nodes }: { nodes: { id: UUID; name: string }[] }) {
  const [nodeId, setNodeId] = useState('');
  const selected = nodeId || nodes[0]?.id || '';
  const { data: health, isLoading, error } = useQuery({
    queryKey: ['monitoring', 'health', selected],
    queryFn: () => api.getNodeHealth(selected as UUID),
    enabled: !!selected,
  });

  if (!nodes.length) {
    return (
      <Card>
        <p className="text-sm text-dark-500 py-6 text-center">Add nodes in Topology to see health scores.</p>
      </Card>
    );
  }
  const score = health?.health_score ?? 0;
  return (
    <Card>
      <div className="sm:w-72 mb-6">
        <Select label="Node" value={selected} onChange={(e) => setNodeId(e.target.value)} options={nodes.map((node) => ({ value: node.id, label: node.name }))} />
      </div>
      {isLoading ? (
        <LoadingSpinner />
      ) : error ? (
        <Alert variant="danger"><p className="text-sm">{describeError(error, 'Health query failed')}</p></Alert>
      ) : health ? (
        <div className="grid gap-6 md:grid-cols-3">
          <div className="flex flex-col items-center justify-center p-6 border border-dark-200 rounded-lg">
            {Object.keys(health.metrics).length === 0 ? (
              <p className="text-5xl font-bold text-dark-300" title="No recent metric samples to score">—</p>
            ) : (
              <p className={`text-5xl font-bold ${score >= 80 ? 'text-green-600' : score >= 50 ? 'text-yellow-600' : 'text-red-600'}`}>{Math.round(score)}</p>
            )}
            <p className="text-sm text-dark-500 mt-1">Health score</p>
            <Badge variant={health.status === 'healthy' || health.status === 'online' ? 'success' : health.status === 'degraded' ? 'warning' : 'gray'} className="mt-2">{health.status}</Badge>
          </div>
          <div className="md:col-span-2 space-y-4">
            <div>
              <p className="text-sm font-medium mb-2">Latest metrics</p>
              {Object.keys(health.metrics).length === 0 ? (
                <p className="text-sm text-dark-500">No recent samples for this node.</p>
              ) : (
                <div className="grid gap-2 sm:grid-cols-2">
                  {Object.entries(health.metrics).map(([name, value]) => (
                    <div key={name} className="flex justify-between text-sm bg-dark-50 rounded px-3 py-2">
                      <code>{name}</code>
                      <span className="font-medium">{typeof value === 'number' ? value.toFixed(2) : String(value)}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
            <div>
              <p className="text-sm font-medium mb-2">Issues</p>
              {health.issues.length === 0 ? (
                <p className="text-sm text-dark-500">No issues detected.</p>
              ) : (
                <ul className="space-y-1 text-sm">
                  {health.issues.map((issue, index) => (
                    <li key={index} className="flex gap-2">
                      <Badge variant={severityVariant(String(issue.severity ?? 'warning'))}>{String(issue.severity ?? 'warning')}</Badge>
                      {String(issue.message ?? issue.detail ?? JSON.stringify(issue))}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        </div>
      ) : null}
    </Card>
  );
}

function CreateRuleModal({ definitions, onClose, onCreated }: { definitions: MetricDefinitionResponse[]; onClose: () => void; onCreated: () => void }) {
  const [form, setForm] = useState<AlertRuleCreate>({
    name: '',
    metric_name: definitions[0]?.name ?? 'cpu_usage',
    condition: 'gt',
    threshold: 90,
    duration_seconds: 300,
    severity: 'warning',
  });
  const mutation = useMutation({
    mutationFn: () => api.createAlertRule({ ...form, name: form.name.trim(), metric_name: form.metric_name.trim() }),
    onSuccess: () => {
      toast.success('Alert rule created');
      onCreated();
      onClose();
    },
    onError: (error) => toast.error('Could not create rule', describeError(error, 'Request failed')),
  });

  return (
    <Modal isOpen onClose={onClose} title="Create Alert Rule" size="lg">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (form.name.trim() && form.metric_name.trim()) mutation.mutate();
        }}
      >
        <Input label="Name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="High CPU on core routers" required />
        <div className="grid gap-4 sm:grid-cols-3">
          <Input label="Metric" value={form.metric_name} onChange={(e) => setForm({ ...form, metric_name: e.target.value })} list="metric-names" />
          <Select
            label="Condition"
            value={form.condition}
            onChange={(e) => setForm({ ...form, condition: e.target.value as AlertRuleCreate['condition'] })}
            options={Object.entries(CONDITIONS).map(([value, symbol]) => ({ value, label: `${symbol} (${value})` }))}
          />
          <Input label="Threshold" type="number" step="any" value={String(form.threshold)} onChange={(e) => setForm({ ...form, threshold: Number(e.target.value) })} />
        </div>
        <datalist id="metric-names">
          {definitions.map((definition) => (
            <option key={definition.id} value={definition.name} />
          ))}
        </datalist>
        <div className="grid gap-4 sm:grid-cols-2">
          <Input label="For (seconds)" type="number" min={0} value={String(form.duration_seconds)} onChange={(e) => setForm({ ...form, duration_seconds: Number(e.target.value) })} />
          <Select
            label="Severity"
            value={form.severity}
            onChange={(e) => setForm({ ...form, severity: e.target.value as AlertRuleCreate['severity'] })}
            options={[
              { value: 'info', label: 'Info' },
              { value: 'warning', label: 'Warning' },
              { value: 'critical', label: 'Critical' },
            ]}
          />
        </div>
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" loading={mutation.isPending}>Create</Button>
        </div>
      </form>
    </Modal>
  );
}
