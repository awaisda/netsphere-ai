import { Card, Button, Badge, Table, Pagination, Tabs, LoadingSpinner, Modal, Input, Select, Textarea, Alert } from '../../components/ui';
import { Plus, Zap, Play, AlertTriangle, Trash2, Check, X } from 'lucide-react';
import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../../api/client';
import { toast } from '../../stores/toast';
import { describeError, useAuth } from '../../stores/auth';
import type { AutomationJobCreate, AutomationJobResponse, AutomationRunResponse, UUID } from '../../types/api';

type JobType = AutomationJobCreate['job_type'];

const JOB_TYPES: { value: JobType; label: string; hint: string }[] = [
  { value: 'diagnostic', label: 'Diagnostic', hint: 'Runs diagnostic checks against target nodes or an IP.' },
  { value: 'connectivity_test', label: 'Connectivity test', hint: 'Path + probe from a source node to each target node.' },
  { value: 'validation', label: 'Validation', hint: 'Finds isolated nodes, duplicate IPs and exhausted subnets.' },
  { value: 'alert_generation', label: 'Alert generation', hint: 'Evaluates alert rules (dry run reports without creating alerts).' },
  { value: 'report_generation', label: 'Report', hint: 'Summarises nodes, alerts and security posture.' },
];

const runVariant = (status: AutomationRunResponse['status']) =>
  status === 'completed' ? 'success' : status === 'running' || status === 'pending' ? 'info' : status === 'waiting_approval' ? 'warning' : status === 'failed' ? 'danger' : 'gray';

export default function Automation() {
  const queryClient = useQueryClient();
  const { hasPermission } = useAuth();
  const canWrite = hasPermission('automation', 'write');
  const [activeTab, setActiveTab] = useState('jobs');
  const [page, setPage] = useState(1);
  const [pageSize] = useState(20);
  const [showCreate, setShowCreate] = useState(false);
  const [runJob, setRunJob] = useState<AutomationJobResponse | null>(null);
  const [viewRun, setViewRun] = useState<AutomationRunResponse | null>(null);

  const { data: jobs, isLoading: jobsLoading } = useQuery({
    queryKey: ['automation', 'jobs', page],
    queryFn: () => api.getAutomationJobs({ page, page_size: pageSize }),
  });

  const { data: runs } = useQuery({
    queryKey: ['automation', 'runs'],
    queryFn: () => api.getAutomationRuns({ page: 1, page_size: 100 }),
    refetchInterval: (query) =>
      query.state.data?.items.some((run) => run.status === 'pending' || run.status === 'running') ? 3000 : false,
  });

  const jobName = useMemo(() => {
    const names = new Map((jobs?.items ?? []).map((job) => [job.id, job.name]));
    return (id: UUID) => names.get(id) ?? id.slice(0, 8);
  }, [jobs]);

  const refresh = () => queryClient.invalidateQueries({ queryKey: ['automation'] });

  const deleteJob = useMutation({
    mutationFn: (jobId: UUID) => api.deleteAutomationJob(jobId),
    onSuccess: () => {
      toast.success('Job deleted');
      refresh();
    },
    onError: (error) => toast.error('Delete failed', describeError(error, 'Request failed')),
  });

  const approve = useMutation({
    mutationFn: (runId: UUID) => api.approveAutomationRun(runId),
    onSuccess: () => {
      toast.success('Run approved', 'Execution has started.');
      refresh();
    },
    onError: (error) => toast.error('Approval failed', describeError(error, 'Request failed')),
  });

  const reject = useMutation({
    mutationFn: ({ runId, reason }: { runId: UUID; reason: string }) => api.rejectAutomationRun(runId, reason),
    onSuccess: () => {
      toast.info('Run rejected');
      refresh();
    },
    onError: (error) => toast.error('Reject failed', describeError(error, 'Request failed')),
  });

  const pending = (runs?.items ?? []).filter((run) => run.status === 'waiting_approval');

  const approvalButtons = (row: AutomationRunResponse) =>
    canWrite && row.status === 'waiting_approval' ? (
      <>
        <Button variant="ghost" size="sm" className="text-green-600" onClick={() => approve.mutate(row.id)}>
          <Check className="w-4 h-4" /> Approve
        </Button>
        <Button
          variant="ghost"
          size="sm"
          className="text-red-600"
          onClick={() => {
            const reason = window.prompt('Reason for rejecting this run?');
            if (reason !== null) reject.mutate({ runId: row.id, reason }); // null = cancelled
          }}
        >
          <X className="w-4 h-4" /> Reject
        </Button>
      </>
    ) : null;

  const runColumns = [
    { key: 'job_id', header: 'Job', render: (row: AutomationRunResponse) => <span className="font-medium">{jobName(row.job_id)}</span> },
    { key: 'status', header: 'Status', render: (row: AutomationRunResponse) => <Badge variant={runVariant(row.status)}>{row.status.replace('_', ' ')}</Badge> },
    { key: 'dry_run', header: 'Mode', render: (row: AutomationRunResponse) => <Badge variant={row.dry_run ? 'info' : 'warning'}>{row.dry_run ? 'dry run' : 'live'}</Badge> },
    {
      key: 'result_summary',
      header: 'Result',
      render: (row: AutomationRunResponse) => (
        <span className="text-sm text-dark-600 line-clamp-2">{row.error_message || row.result_summary || '-'}</span>
      ),
    },
    { key: 'created_at', header: 'Created', render: (row: AutomationRunResponse) => new Date(row.created_at).toLocaleString() },
    {
      key: 'actions',
      header: '',
      render: (row: AutomationRunResponse) => (
        <div className="flex items-center gap-1">
          <Button variant="ghost" size="sm" onClick={() => setViewRun(row)}>View</Button>
          {approvalButtons(row)}
        </div>
      ),
    },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-dark-900">Automation Engine</h1>
          <p className="text-dark-600">Schedule, approve, and execute automated network operations</p>
        </div>
        {canWrite && <Button onClick={() => setShowCreate(true)}><Plus className="w-4 h-4" /> Create Job</Button>}
      </div>

      <Tabs
        tabs={[
          { id: 'jobs', label: 'Automation Jobs', icon: <Zap className="w-4 h-4" /> },
          { id: 'runs', label: 'Job Runs', icon: <Play className="w-4 h-4" /> },
          { id: 'approvals', label: `Approvals${pending.length ? ` (${pending.length})` : ''}`, icon: <AlertTriangle className="w-4 h-4" /> },
        ]}
        activeTab={activeTab}
        onChange={setActiveTab}
      />

      {activeTab === 'jobs' && (
        <Card>
          {jobsLoading ? (
            <LoadingSpinner />
          ) : (
            <>
              <Table<AutomationJobResponse>
                columns={[
                  { key: 'name', header: 'Name', render: (row) => <span className="font-medium">{row.name}</span> },
                  { key: 'job_type', header: 'Type', render: (row) => <Badge variant="info">{row.job_type}</Badge> },
                  { key: 'schedule_cron', header: 'Schedule', render: (row) => (row.schedule_cron ? <code className="px-2 py-1 bg-dark-100 rounded text-sm">{row.schedule_cron}</code> : <span className="text-dark-400">Manual</span>) },
                  { key: 'requires_approval', header: 'Approval', render: (row) => <Badge variant={row.requires_approval ? 'warning' : 'gray'}>{row.requires_approval ? 'Required' : 'No'}</Badge> },
                  {
                    key: 'actions',
                    header: '',
                    render: (row) =>
                      canWrite ? (
                        <div className="flex items-center gap-1">
                          <Button variant="ghost" size="sm" onClick={() => setRunJob(row)} disabled={!row.is_enabled}>
                            <Play className="w-4 h-4" /> Run
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            className="text-red-600"
                            aria-label={`Delete ${row.name}`}
                            onClick={() => {
                              if (window.confirm(`Delete job "${row.name}" and its run history?`)) deleteJob.mutate(row.id);
                            }}
                          >
                            <Trash2 className="w-4 h-4" />
                          </Button>
                        </div>
                      ) : null,
                  },
                ]}
                data={jobs?.items || []}
                keyField="id"
                emptyMessage="No automation jobs yet. Create one to get started."
              />
              {jobs && jobs.pages > 1 && <Pagination currentPage={page} totalPages={jobs.pages} onPageChange={setPage} />}
            </>
          )}
        </Card>
      )}

      {activeTab === 'runs' && (
        <Card>
          <Table<AutomationRunResponse> columns={runColumns} data={runs?.items || []} keyField="id" emptyMessage="No job runs yet" />
        </Card>
      )}

      {activeTab === 'approvals' && (
        <Card>
          {pending.length === 0 ? (
            <p className="text-sm text-dark-500 py-6 text-center">No runs are waiting for approval.</p>
          ) : (
            <Table<AutomationRunResponse> columns={runColumns} data={pending} keyField="id" />
          )}
        </Card>
      )}

      {showCreate && <CreateJobModal onClose={() => setShowCreate(false)} onCreated={refresh} />}
      {runJob && (
        <RunJobModal
          job={runJob}
          onClose={() => setRunJob(null)}
          onStarted={(run) => {
            setRunJob(null);
            refresh();
            setActiveTab(run.status === 'waiting_approval' ? 'approvals' : 'runs');
          }}
        />
      )}
      {viewRun && <RunDetailModal run={viewRun} jobName={jobName(viewRun.job_id)} onClose={() => setViewRun(null)} />}
    </div>
  );
}

function CreateJobModal({ onClose, onCreated }: { onClose: () => void; onCreated: () => void }) {
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [jobType, setJobType] = useState<JobType>('validation');
  const [schedule, setSchedule] = useState('');
  const [requiresApproval, setRequiresApproval] = useState(false);
  const [targetNodes, setTargetNodes] = useState<UUID[]>([]);
  const [sourceNode, setSourceNode] = useState('');
  const [targetIp, setTargetIp] = useState('');
  const [port, setPort] = useState('');

  const { data: topology } = useQuery({ queryKey: ['topology', {}], queryFn: () => api.getTopology() });
  const nodes = topology?.nodes ?? [];

  const mutation = useMutation({
    mutationFn: () => {
      const parameters: Record<string, unknown> = {};
      if (sourceNode) parameters.source_node_id = sourceNode;
      if (targetIp.trim()) parameters.target_ip = targetIp.trim();
      if (port) {
        parameters.port = Number(port);
        parameters.target_port = Number(port);
      }
      return api.createAutomationJob({
        name: name.trim(),
        description: description.trim() || undefined,
        job_type: jobType,
        schedule_cron: schedule.trim() || undefined,
        parameters,
        target_nodes: targetNodes,
        requires_approval: requiresApproval,
        dry_run_by_default: true,
      });
    },
    onSuccess: () => {
      toast.success('Job created');
      onCreated();
      onClose();
    },
    onError: (error) => toast.error('Could not create job', describeError(error, 'Request failed')),
  });

  const needsTargets = jobType === 'diagnostic' || jobType === 'connectivity_test';
  const valid =
    name.trim().length > 0 &&
    (jobType !== 'connectivity_test' || (sourceNode && targetNodes.length > 0)) &&
    (jobType !== 'diagnostic' || targetNodes.length > 0 || /^(\d{1,3}\.){3}\d{1,3}$/.test(targetIp.trim()));

  return (
    <Modal isOpen onClose={onClose} title="Create Automation Job" size="lg">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (valid) mutation.mutate();
        }}
      >
        <Input label="Name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Nightly topology validation" required />
        <Select
          label="Job type"
          value={jobType}
          onChange={(e) => setJobType(e.target.value as JobType)}
          options={JOB_TYPES.map((type) => ({ value: type.value, label: type.label }))}
        />
        <p className="text-xs text-dark-500 -mt-2">{JOB_TYPES.find((type) => type.value === jobType)?.hint}</p>
        <Textarea label="Description (optional)" value={description} onChange={(e) => setDescription(e.target.value)} rows={2} />

        {jobType === 'connectivity_test' && (
          <Select
            label="Source node"
            value={sourceNode}
            onChange={(e) => setSourceNode(e.target.value)}
            options={[{ value: '', label: 'Select source' }, ...nodes.map((node) => ({ value: node.id, label: node.name }))]}
          />
        )}
        {needsTargets && (
          <div>
            <p className="text-sm font-medium text-dark-700 mb-1">Target nodes</p>
            <div className="max-h-36 overflow-y-auto border border-dark-200 rounded-lg p-2 grid gap-1 sm:grid-cols-2">
              {nodes.map((node) => (
                <label key={node.id} className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={targetNodes.includes(node.id)}
                    onChange={(e) => setTargetNodes((prev) => (e.target.checked ? [...prev, node.id] : prev.filter((id) => id !== node.id)))}
                  />
                  {node.name}
                </label>
              ))}
              {nodes.length === 0 && <span className="text-sm text-dark-400">No topology nodes yet</span>}
            </div>
          </div>
        )}
        {needsTargets && (
          <div className="grid gap-4 sm:grid-cols-2">
            {jobType === 'diagnostic' && (
              <Input label="…or target IP" value={targetIp} onChange={(e) => setTargetIp(e.target.value)} placeholder="10.0.0.1" />
            )}
            <Input label="Port (optional)" type="number" min={1} max={65535} value={port} onChange={(e) => setPort(e.target.value)} />
          </div>
        )}
        <Input
          label="Schedule (cron, optional)"
          value={schedule}
          onChange={(e) => setSchedule(e.target.value)}
          placeholder="0 2 * * *"
          helperText="Leave empty for manual runs."
        />
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={requiresApproval} onChange={(e) => setRequiresApproval(e.target.checked)} />
          Live (non dry-run) runs require approval by another administrator
        </label>
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" disabled={!valid} loading={mutation.isPending}>Create</Button>
        </div>
      </form>
    </Modal>
  );
}

function RunJobModal({
  job,
  onClose,
  onStarted,
}: {
  job: AutomationJobResponse;
  onClose: () => void;
  onStarted: (run: AutomationRunResponse) => void;
}) {
  const [dryRun, setDryRun] = useState(job.dry_run_by_default);
  const mutation = useMutation({
    mutationFn: () => api.runAutomationJob(job.id, { dry_run: dryRun, parameters: {} }),
    onSuccess: (run) => {
      if (run.status === 'waiting_approval') toast.info('Run is waiting for approval');
      else toast.success('Run started', job.name);
      onStarted(run);
    },
    onError: (error) => toast.error('Could not start run', describeError(error, 'Request failed')),
  });

  return (
    <Modal isOpen onClose={onClose} title={`Run "${job.name}"`} size="md">
      <div className="space-y-4">
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={dryRun} onChange={(e) => setDryRun(e.target.checked)} />
          Dry run (report only, no changes)
        </label>
        {!dryRun && job.requires_approval && (
          <Alert variant="warning">
            <p className="text-sm">This live run needs approval before it executes.</p>
          </Alert>
        )}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button onClick={() => mutation.mutate()} loading={mutation.isPending}>
            <Play className="w-4 h-4" /> Run
          </Button>
        </div>
      </div>
    </Modal>
  );
}

function RunDetailModal({ run, jobName, onClose }: { run: AutomationRunResponse; jobName: string; onClose: () => void }) {
  const { data } = useQuery({
    queryKey: ['automation', 'run', run.id],
    queryFn: () => api.getAutomationRun(run.id),
    refetchInterval: (query) => (query.state.data && ['completed', 'failed', 'cancelled'].includes(query.state.data.status) ? false : 2000),
  });
  const current = data ?? run;
  const result = (current.parameters?._result ?? null) as Record<string, unknown> | null;
  const findings = (result?.findings ?? []) as { type: string; severity: string; detail: string; node?: string; subnet?: string }[];

  return (
    <Modal isOpen onClose={onClose} title={jobName} size="full">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <Badge variant={runVariant(current.status)}>{current.status.replace('_', ' ')}</Badge>
          <Badge variant={current.dry_run ? 'info' : 'warning'}>{current.dry_run ? 'dry run' : 'live'}</Badge>
          {current.completed_at && <span className="text-dark-500">Finished {new Date(current.completed_at).toLocaleString()}</span>}
        </div>
        {current.error_message && (
          <Alert variant="danger">
            <p className="text-sm">{current.error_message}</p>
          </Alert>
        )}
        {current.result_summary && <p className="font-medium">{current.result_summary}</p>}
        {findings.length > 0 && (
          <div className="space-y-2">
            {findings.map((finding, index) => (
              <div key={index} className="flex items-start gap-2 text-sm border border-dark-200 rounded-lg p-2">
                <Badge variant={finding.severity === 'critical' ? 'danger' : finding.severity === 'warning' ? 'warning' : 'gray'}>{finding.severity}</Badge>
                <span>
                  <span className="font-medium">{finding.node || finding.subnet}</span> — {finding.detail}
                </span>
              </div>
            ))}
          </div>
        )}
        {result && findings.length === 0 && (
          <pre className="text-xs bg-dark-50 p-3 rounded max-h-80 overflow-auto">{JSON.stringify(result, null, 2)}</pre>
        )}
      </div>
    </Modal>
  );
}
