import { Card, Button, Badge, Table, Pagination, Input, Select, Tabs, Alert, Modal, LoadingSpinner } from '../../components/ui';
import { Plus, Stethoscope, Play, Route } from 'lucide-react';
import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../../api/client';
import { toast } from '../../stores/toast';
import { describeError, useAuth } from '../../stores/auth';
import type {
  ConnectivityTestResponse,
  DiagnosticCheckResponse,
  DiagnosticRunResponse,
  UUID,
} from '../../types/api';

const statusVariant = (status: string) =>
  status === 'completed' || status === 'pass'
    ? 'success'
    : status === 'running'
      ? 'info'
      : status === 'failed' || status === 'fail'
        ? 'danger'
        : status === 'skipped'
          ? 'gray'
          : 'warning';

export default function Diagnostics() {
  const queryClient = useQueryClient();
  const { hasPermission } = useAuth();
  const canRun = hasPermission('diagnostics', 'write');
  const [activeTab, setActiveTab] = useState('checks');
  const [page, setPage] = useState(1);
  const [pageSize] = useState(20);
  const [showRun, setShowRun] = useState(false);
  const [presetCheck, setPresetCheck] = useState<UUID | null>(null);
  const [selectedRun, setSelectedRun] = useState<UUID | null>(null);

  const { data: checks } = useQuery({
    queryKey: ['diagnostics', 'checks'],
    queryFn: () => api.getDiagnosticChecks(),
  });

  const { data: runs } = useQuery({
    queryKey: ['diagnostics', 'runs', page],
    queryFn: () => api.getDiagnosticRuns({ page, page_size: pageSize }),
    // Poll while something is still executing; WebSocket events also refresh this.
    refetchInterval: (query) =>
      query.state.data?.items.some((run) => run.status === 'pending' || run.status === 'running') ? 3000 : false,
  });

  const { data: topology } = useQuery({
    queryKey: ['topology', {}],
    queryFn: () => api.getTopology(),
  });
  const nodes = useMemo(() => topology?.nodes ?? [], [topology]);
  const nodeOptions = useMemo(
    () => nodes.map((node) => ({ value: node.id, label: `${node.name}${node.management_ip ? ` (${node.management_ip})` : ''}` })),
    [nodes],
  );

  const openRun = (checkId: UUID | null = null) => {
    setPresetCheck(checkId);
    setShowRun(true);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-dark-900">Network Diagnostics</h1>
          <p className="text-dark-600">Troubleshoot connectivity, performance, and configuration issues</p>
        </div>
        {canRun && <Button onClick={() => openRun()}><Plus className="w-4 h-4" /> Run Diagnostics</Button>}
      </div>

      <Tabs
        tabs={[
          { id: 'checks', label: 'Available Checks', icon: <Stethoscope className="w-4 h-4" /> },
          { id: 'runs', label: 'Diagnostic Runs', icon: <Play className="w-4 h-4" /> },
          { id: 'connectivity', label: 'Connectivity Test', icon: <Route className="w-4 h-4" /> },
        ]}
        activeTab={activeTab}
        onChange={setActiveTab}
      />

      {activeTab === 'checks' && (
        <Card>
          <Table<DiagnosticCheckResponse>
            columns={[
              { key: 'name', header: 'Name', render: (row) => <span className="font-medium">{row.display_name || row.name}</span> },
              { key: 'category', header: 'Category' },
              { key: 'check_type', header: 'Type', render: (row) => <Badge variant="info">{row.check_type}</Badge> },
              { key: 'description', header: 'Description' },
              { key: 'timeout_seconds', header: 'Timeout (s)' },
              {
                key: 'actions',
                header: '',
                render: (row) =>
                  canRun ? (
                    <Button variant="ghost" size="sm" onClick={() => openRun(row.id)}>
                      <Play className="w-4 h-4" /> Run
                    </Button>
                  ) : null,
              },
            ]}
            data={checks || []}
            keyField="id"
            emptyMessage="No diagnostic checks configured"
          />
        </Card>
      )}

      {activeTab === 'runs' && (
        <Card>
          <Table<DiagnosticRunResponse>
            columns={[
              { key: 'name', header: 'Name', render: (row) => <span className="font-medium">{row.name || 'Unnamed'}</span> },
              {
                key: 'target_ip',
                header: 'Target',
                render: (row) =>
                  row.target_ip ? (
                    <code className="text-sm">{row.target_ip}{row.target_port ? `:${row.target_port}` : ''}</code>
                  ) : (
                    nodes.find((n) => n.id === row.target_node_id)?.name ?? '-'
                  ),
              },
              { key: 'status', header: 'Status', render: (row) => <Badge variant={statusVariant(row.status)}>{row.status}</Badge> },
              { key: 'created_at', header: 'Created', render: (row) => new Date(row.created_at).toLocaleString() },
              { key: 'completed_at', header: 'Completed', render: (row) => (row.completed_at ? new Date(row.completed_at).toLocaleString() : '-') },
              { key: 'actions', header: '', render: (row) => <Button variant="ghost" size="sm" onClick={() => setSelectedRun(row.id)}>View</Button> },
            ]}
            data={runs?.items || []}
            keyField="id"
            emptyMessage="No diagnostic runs yet"
          />
          {runs && runs.pages > 1 && <Pagination currentPage={page} totalPages={runs.pages} onPageChange={setPage} />}
        </Card>
      )}

      {activeTab === 'connectivity' && (
        <ConnectivityTest nodeOptions={nodeOptions} nodeName={(id) => nodes.find((n) => n.id === id)?.name ?? id} />
      )}

      {showRun && (
        <RunDiagnosticsModal
          checks={checks || []}
          nodeOptions={nodeOptions}
          presetCheck={presetCheck}
          onClose={() => setShowRun(false)}
          onStarted={(runId) => {
            setShowRun(false);
            setActiveTab('runs');
            setSelectedRun(runId);
            queryClient.invalidateQueries({ queryKey: ['diagnostics', 'runs'] });
          }}
        />
      )}

      {selectedRun && <RunDetailModal runId={selectedRun} checks={checks || []} onClose={() => setSelectedRun(null)} />}
    </div>
  );
}

function RunDiagnosticsModal({
  checks,
  nodeOptions,
  presetCheck,
  onClose,
  onStarted,
}: {
  checks: DiagnosticCheckResponse[];
  nodeOptions: { value: string; label: string }[];
  presetCheck: UUID | null;
  onClose: () => void;
  onStarted: (runId: UUID) => void;
}) {
  const enabledChecks = checks.filter((check) => check.is_enabled);
  const [name, setName] = useState('');
  const [targetMode, setTargetMode] = useState<'ip' | 'node'>('ip');
  const [targetIp, setTargetIp] = useState('');
  const [targetNode, setTargetNode] = useState('');
  const [port, setPort] = useState('');
  const [selected, setSelected] = useState<UUID[]>(presetCheck ? [presetCheck] : enabledChecks.map((c) => c.id));

  const mutation = useMutation({
    mutationFn: () =>
      api.createDiagnosticRun({
        name: name.trim() || undefined,
        target_ip: targetMode === 'ip' ? targetIp.trim() : undefined,
        target_node_id: targetMode === 'node' ? targetNode : undefined,
        target_port: port ? Number(port) : undefined,
        check_ids: selected,
      }),
    onSuccess: (run) => {
      toast.success('Diagnostics started', 'Results appear as checks complete.');
      onStarted(run.id);
    },
    onError: (error) => toast.error('Could not start diagnostics', describeError(error, 'Request failed')),
  });

  const ipValid = /^(\d{1,3}\.){3}\d{1,3}$/.test(targetIp.trim());
  const canSubmit = selected.length > 0 && (targetMode === 'ip' ? ipValid : !!targetNode);

  return (
    <Modal isOpen onClose={onClose} title="Run Diagnostics" size="lg">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (canSubmit) mutation.mutate();
        }}
      >
        <Input label="Name (optional)" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Web tier reachability" />
        <div className="flex gap-4 text-sm">
          <label className="flex items-center gap-2">
            <input type="radio" checked={targetMode === 'ip'} onChange={() => setTargetMode('ip')} /> Target IP
          </label>
          <label className="flex items-center gap-2">
            <input type="radio" checked={targetMode === 'node'} onChange={() => setTargetMode('node')} /> Topology node
          </label>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          {targetMode === 'ip' ? (
            <Input
              label="Target IP"
              value={targetIp}
              onChange={(e) => setTargetIp(e.target.value)}
              placeholder="10.0.0.1"
              error={targetIp && !ipValid ? 'Enter an IPv4 address' : undefined}
            />
          ) : (
            <Select
              label="Target node"
              value={targetNode}
              onChange={(e) => setTargetNode(e.target.value)}
              options={[{ value: '', label: 'Select a node' }, ...nodeOptions]}
            />
          )}
          <Input label="Port (TCP checks)" type="number" min={1} max={65535} value={port} onChange={(e) => setPort(e.target.value)} placeholder="80" />
        </div>
        <div>
          <p className="text-sm font-medium text-dark-700 mb-2">Checks</p>
          <div className="grid gap-2 sm:grid-cols-2">
            {enabledChecks.map((check) => (
              <label key={check.id} className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={selected.includes(check.id)}
                  onChange={(e) =>
                    setSelected((prev) => (e.target.checked ? [...prev, check.id] : prev.filter((id) => id !== check.id)))
                  }
                />
                {check.display_name || check.name}
              </label>
            ))}
          </div>
        </div>
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" disabled={!canSubmit} loading={mutation.isPending}>Start</Button>
        </div>
      </form>
    </Modal>
  );
}

function RunDetailModal({ runId, checks, onClose }: { runId: UUID; checks: DiagnosticCheckResponse[]; onClose: () => void }) {
  const { data: run } = useQuery({
    queryKey: ['diagnostics', 'run', runId],
    queryFn: () => api.getDiagnosticRun(runId),
    refetchInterval: (query) => (query.state.data && ['completed', 'failed'].includes(query.state.data.status) ? false : 2000),
  });
  const finished = !!run && ['completed', 'failed'].includes(run.status);
  const { data: report } = useQuery({
    queryKey: ['diagnostics', 'report', runId],
    queryFn: () => api.getDiagnosticReport(runId),
    enabled: finished,
    retry: false,
  });
  const checkName = (id: UUID) => {
    const check = checks.find((c) => c.id === id);
    return check?.display_name || check?.name || id;
  };

  return (
    <Modal isOpen onClose={onClose} title={run?.name || 'Diagnostic run'} size="full">
      {!run ? (
        <LoadingSpinner />
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <Badge variant={statusVariant(run.status)}>{run.status}</Badge>
            {run.target_ip && (
              <span>
                Target <code>{run.target_ip}{run.target_port ? `:${run.target_port}` : ''}</code>
              </span>
            )}
            {!finished && <span className="text-dark-500">Running checks…</span>}
          </div>

          {report && (
            <Alert
              variant={
                report.severity === 'critical' || report.severity === 'high'
                  ? 'danger'
                  : report.severity === 'medium'
                    ? 'warning'
                    : 'success'
              }
            >
              <p className="font-medium">{report.problem_summary}</p>
              {report.root_cause && <p className="mt-1 text-sm">Root cause: {report.root_cause}</p>}
              {report.recommended_solution && <p className="mt-1 text-sm">Recommendation: {report.recommended_solution}</p>}
            </Alert>
          )}

          <div className="space-y-2">
            {run.results.map((result) => (
              <div key={result.id} className="border border-dark-200 rounded-lg p-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium">{checkName(result.check_id)}</span>
                  <span className="flex items-center gap-2 text-xs text-dark-500">
                    {result.duration_ms != null && `${result.duration_ms} ms`}
                    <Badge variant={statusVariant(result.status ?? 'skipped')}>{result.status ?? 'unknown'}</Badge>
                  </span>
                </div>
                {result.output && (
                  <pre className="mt-2 text-xs bg-dark-50 p-2 rounded whitespace-pre-wrap max-h-40 overflow-auto">{result.output}</pre>
                )}
              </div>
            ))}
            {run.results.length === 0 && <p className="text-sm text-dark-500">No results yet.</p>}
          </div>
        </div>
      )}
    </Modal>
  );
}

function ConnectivityTest({
  nodeOptions,
  nodeName,
}: {
  nodeOptions: { value: string; label: string }[];
  nodeName: (id: UUID) => string;
}) {
  const [source, setSource] = useState('');
  const [target, setTarget] = useState('');
  const [port, setPort] = useState('');
  const [protocol, setProtocol] = useState<'tcp' | 'udp' | 'icmp'>('tcp');
  const [result, setResult] = useState<ConnectivityTestResponse | null>(null);

  const mutation = useMutation({
    mutationFn: () => api.testConnectivity({ source, target, port: port ? Number(port) : undefined, protocol }),
    onSuccess: setResult,
    onError: (error) => toast.error('Connectivity test failed', describeError(error, 'Request failed')),
  });

  return (
    <Card className="max-w-2xl">
      <h2 className="text-lg font-semibold mb-4">Connectivity Test</h2>
      <p className="text-sm text-dark-500 mb-4">
        Finds the shortest active path through the topology, then probes the target's management IP.
      </p>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          mutation.mutate();
        }}
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <Select label="Source node" value={source} onChange={(e) => setSource(e.target.value)} options={[{ value: '', label: 'Select source' }, ...nodeOptions]} />
          <Select label="Target node" value={target} onChange={(e) => setTarget(e.target.value)} options={[{ value: '', label: 'Select target' }, ...nodeOptions]} />
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Input label="Port (optional)" type="number" min={1} max={65535} value={port} onChange={(e) => setPort(e.target.value)} placeholder="80" />
          <Select
            label="Protocol"
            value={protocol}
            onChange={(e) => setProtocol(e.target.value as 'tcp' | 'udp' | 'icmp')}
            options={[
              { value: 'tcp', label: 'TCP' },
              { value: 'udp', label: 'UDP' },
              { value: 'icmp', label: 'ICMP' },
            ]}
          />
        </div>
        <Button type="submit" disabled={!source || !target || source === target} loading={mutation.isPending}>
          Run Test
        </Button>
      </form>

      {result && (
        <div className="mt-6 space-y-3">
          <Alert variant={result.success ? 'success' : 'danger'}>
            <p className="font-medium">{result.success ? 'Reachable' : 'Not reachable'}</p>
            <p className="text-sm">
              {result.hops} hop(s)
              {result.latency_ms != null ? ` · ${result.latency_ms} ms` : ''}
              {result.error ? ` · ${result.error}` : ''}
            </p>
          </Alert>
          {result.path.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 text-sm">
              {result.path.map((id, index) => (
                <span key={id} className="flex items-center gap-2">
                  {index > 0 && <span className="text-dark-400">→</span>}
                  <Badge variant="info">{nodeName(id)}</Badge>
                </span>
              ))}
            </div>
          )}
        </div>
      )}
    </Card>
  );
}
