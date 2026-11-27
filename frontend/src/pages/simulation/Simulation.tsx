import { Card, Button, Badge, Table, Tabs, LoadingSpinner, Alert, Modal, Input, Select, Textarea } from '../../components/ui';
import { Plus, Cpu, Play, Square, Trash2, Maximize, Zap, X } from 'lucide-react';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../../api/client';
import { toast } from '../../stores/toast';
import { describeError, useAuth } from '../../stores/auth';
import type { ImpairmentCreate, ImpairmentResponse, SimulationTopologyResponse, UUID } from '../../types/api';

const TEMPLATE = {
  nodes: [
    { name: 'r1', type: 'router', image: 'alpine:3.20' },
    { name: 'h1', type: 'host', image: 'alpine:3.20' },
    { name: 'h2', type: 'host', image: 'alpine:3.20' },
  ],
  links: [
    { source: 'h1', target: 'r1' },
    { source: 'h2', target: 'r1' },
  ],
};

const statusVariant = (status: SimulationTopologyResponse['status']) =>
  status === 'running' ? 'success' : status === 'deploying' ? 'info' : status === 'error' ? 'danger' : 'gray';

const IMPAIRMENTS: { value: ImpairmentCreate['type']; label: string; param?: { key: string; label: string; placeholder: string } }[] = [
  { value: 'latency', label: 'Latency', param: { key: 'latency_ms', label: 'Delay (ms)', placeholder: '100' } },
  { value: 'packet_loss', label: 'Packet loss', param: { key: 'loss_percent', label: 'Loss (%)', placeholder: '5' } },
  { value: 'bandwidth_limit', label: 'Bandwidth limit', param: { key: 'rate', label: 'Rate', placeholder: '1mbit' } },
  { value: 'partition', label: 'Partition (link down)' },
];

export default function Simulation() {
  const queryClient = useQueryClient();
  const { hasPermission } = useAuth();
  const canWrite = hasPermission('simulation', 'write');
  const [activeTab, setActiveTab] = useState('topologies');
  const [showCreate, setShowCreate] = useState(false);
  const [viewing, setViewing] = useState<SimulationTopologyResponse | null>(null);
  const [impairTopology, setImpairTopology] = useState<UUID | ''>('');

  const { data: topologies, isLoading } = useQuery({
    queryKey: ['simulation', 'topologies'],
    queryFn: () => api.getSimulationTopologies({ page: 1, page_size: 100 }),
  });
  const all = topologies?.items ?? [];
  const running = all.filter((topology) => topology.status === 'running');
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['simulation'] });

  const deploy = useMutation({
    mutationFn: (id: UUID) => api.deploySimulation(id),
    onSuccess: (topology) => {
      const mode = (topology.deploy_details as { mode?: string } | undefined)?.mode;
      if (topology.status === 'running') toast.success('Simulation deployed', mode === 'docker' ? 'Containers are running.' : 'Docker not available: running in simulated mode.');
      else toast.error('Deployment failed', topology.error_message ?? '');
      refresh();
    },
    onError: (error) => toast.error('Deployment failed', describeError(error, 'Request failed')),
  });
  const destroy = useMutation({
    mutationFn: (id: UUID) => api.destroySimulation(id),
    onSuccess: () => {
      toast.info('Simulation destroyed');
      refresh();
    },
    onError: (error) => toast.error('Destroy failed', describeError(error, 'Request failed')),
  });
  const remove = useMutation({
    mutationFn: (id: UUID) => api.deleteSimulationTopology(id),
    onSuccess: () => {
      toast.success('Topology deleted');
      refresh();
    },
    onError: (error) => toast.error('Delete failed', describeError(error, 'Request failed')),
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-dark-900">Simulation Lab</h1>
          <p className="text-dark-600">Deploy and test network topologies in isolated environments</p>
        </div>
        {canWrite && <Button onClick={() => setShowCreate(true)}><Plus className="w-4 h-4" /> Create Topology</Button>}
      </div>

      <Tabs
        tabs={[
          { id: 'topologies', label: 'Topologies', icon: <Cpu className="w-4 h-4" /> },
          { id: 'deployed', label: `Deployed${running.length ? ` (${running.length})` : ''}`, icon: <Play className="w-4 h-4" /> },
          { id: 'impairments', label: 'Impairments', icon: <Zap className="w-4 h-4" /> },
        ]}
        activeTab={activeTab}
        onChange={setActiveTab}
      />

      {activeTab === 'topologies' && (
        <Card>
          {isLoading ? (
            <LoadingSpinner />
          ) : (
            <Table<SimulationTopologyResponse>
              columns={[
                { key: 'name', header: 'Name', render: (row) => <span className="font-medium">{row.name}</span> },
                { key: 'engine', header: 'Engine', render: (row) => <Badge variant="info">{row.engine}</Badge> },
                { key: 'status', header: 'Status', render: (row) => <Badge variant={statusVariant(row.status)}>{row.status}</Badge> },
                {
                  key: 'nodes',
                  header: 'Nodes',
                  render: (row) => ((row.topology_definition as { nodes?: unknown[] }).nodes ?? []).length,
                },
                { key: 'created_at', header: 'Created', render: (row) => new Date(row.created_at).toLocaleString() },
                {
                  key: 'actions',
                  header: '',
                  render: (row) => (
                    <div className="flex items-center gap-1">
                      {canWrite && ['defined', 'stopped', 'error'].includes(row.status) && (
                        <Button variant="ghost" size="sm" onClick={() => deploy.mutate(row.id)} loading={deploy.isPending && deploy.variables === row.id}>
                          <Play className="w-4 h-4" /> Deploy
                        </Button>
                      )}
                      {canWrite && ['running', 'error'].includes(row.status) && (
                        <Button variant="ghost" size="sm" className="text-red-600" onClick={() => destroy.mutate(row.id)}>
                          <Square className="w-4 h-4" /> Destroy
                        </Button>
                      )}
                      <Button variant="ghost" size="sm" onClick={() => setViewing(row)}>
                        <Maximize className="w-4 h-4" /> View
                      </Button>
                      {canWrite && !['running', 'deploying'].includes(row.status) && (
                        <Button
                          variant="ghost"
                          size="sm"
                          className="text-red-600"
                          aria-label={`Delete ${row.name}`}
                          onClick={() => {
                            if (window.confirm(`Delete topology "${row.name}"?`)) remove.mutate(row.id);
                          }}
                        >
                          <Trash2 className="w-4 h-4" />
                        </Button>
                      )}
                    </div>
                  ),
                },
              ]}
              data={all}
              keyField="id"
              emptyMessage="No simulation topologies. Create one to get started."
            />
          )}
        </Card>
      )}

      {activeTab === 'deployed' && (
        <div className="space-y-4">
          {running.length === 0 && (
            <Card>
              <p className="text-sm text-dark-500 py-6 text-center">Nothing is deployed. Deploy a topology from the Topologies tab.</p>
            </Card>
          )}
          {running.map((topology) => (
            <DeploymentCard key={topology.id} topology={topology} onView={() => setViewing(topology)} onDestroy={canWrite ? () => destroy.mutate(topology.id) : undefined} />
          ))}
        </div>
      )}

      {activeTab === 'impairments' && (
        <Card>
          {running.length === 0 ? (
            <p className="text-sm text-dark-500 py-6 text-center">Deploy a topology to inject impairments.</p>
          ) : (
            <ImpairmentPanel
              topologies={running}
              topologyId={(impairTopology || running[0].id) as UUID}
              onSelect={setImpairTopology}
              canWrite={canWrite}
            />
          )}
        </Card>
      )}

      {showCreate && <CreateTopologyModal onClose={() => setShowCreate(false)} onCreated={refresh} />}
      {viewing && (
        <Modal isOpen onClose={() => setViewing(null)} title={viewing.name} size="full">
          <div className="space-y-3">
            {viewing.error_message && (
              <Alert variant="danger">
                <p className="text-sm">{viewing.error_message}</p>
              </Alert>
            )}
            <p className="text-sm font-medium">Definition</p>
            <pre className="text-xs bg-dark-50 p-3 rounded max-h-64 overflow-auto">{JSON.stringify(viewing.topology_definition, null, 2)}</pre>
            {viewing.deploy_details && Object.keys(viewing.deploy_details).length > 0 && (
              <>
                <p className="text-sm font-medium">Deployment</p>
                <pre className="text-xs bg-dark-50 p-3 rounded max-h-64 overflow-auto">{JSON.stringify(viewing.deploy_details, null, 2)}</pre>
              </>
            )}
          </div>
        </Modal>
      )}
    </div>
  );
}

function DeploymentCard({ topology, onView, onDestroy }: { topology: SimulationTopologyResponse; onView: () => void; onDestroy?: () => void }) {
  const details = (topology.deploy_details ?? {}) as { mode?: string; network?: string; nodes?: { name: string; container?: string; status: string; image?: string }[]; note?: string };
  return (
    <Card>
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 mb-3">
        <div>
          <h3 className="font-semibold">{topology.name}</h3>
          <p className="text-sm text-dark-500">
            {details.mode === 'docker' ? 'Docker' : 'Simulated'} · network <code>{details.network}</code>
            {topology.deployed_at && ` · since ${new Date(topology.deployed_at).toLocaleString()}`}
          </p>
          {details.note && <p className="text-xs text-dark-400 mt-1">{details.note}</p>}
        </div>
        <div className="flex gap-2">
          <Button variant="secondary" size="sm" onClick={onView}>Details</Button>
          {onDestroy && (
            <Button variant="danger" size="sm" onClick={onDestroy}>
              <Square className="w-4 h-4" /> Destroy
            </Button>
          )}
        </div>
      </div>
      <div className="grid gap-2 sm:grid-cols-3">
        {(details.nodes ?? []).map((node) => (
          <div key={node.name} className="border border-dark-200 rounded-lg p-2 text-sm flex items-center justify-between">
            <span>
              <span className="font-medium">{node.name}</span>
              {node.container && <span className="block text-xs text-dark-400">{node.container}</span>}
            </span>
            <Badge variant={node.status === 'running' ? 'success' : 'danger'}>{node.status}</Badge>
          </div>
        ))}
      </div>
    </Card>
  );
}

function ImpairmentPanel({
  topologies,
  topologyId,
  onSelect,
  canWrite,
}: {
  topologies: SimulationTopologyResponse[];
  topologyId: UUID;
  onSelect: (id: UUID) => void;
  canWrite: boolean;
}) {
  const queryClient = useQueryClient();
  const topology = topologies.find((t) => t.id === topologyId) ?? topologies[0];
  const nodeNames = ((topology.topology_definition as { nodes?: { name: string }[] }).nodes ?? []).map((node) => node.name);
  const [type, setType] = useState<ImpairmentCreate['type']>('latency');
  const [node, setNode] = useState(nodeNames[0] ?? '');
  const [value, setValue] = useState('');
  const spec = IMPAIRMENTS.find((item) => item.value === type)!;

  const { data: impairments } = useQuery({
    queryKey: ['simulation', 'impairments', topology.id],
    queryFn: () => api.getImpairments(topology.id),
  });
  const invalidate = () => queryClient.invalidateQueries({ queryKey: ['simulation', 'impairments', topology.id] });

  const inject = useMutation({
    mutationFn: () => {
      const parameters: Record<string, unknown> = {};
      if (spec.param && value) parameters[spec.param.key] = spec.param.key === 'rate' ? value : Number(value);
      return api.injectImpairment(topology.id, { type, target: { node }, parameters });
    },
    onSuccess: () => {
      toast.success('Impairment injected');
      setValue('');
      invalidate();
    },
    onError: (error) => toast.error('Injection failed', describeError(error, 'Request failed')),
  });
  const clear = useMutation({
    mutationFn: (id: UUID) => api.removeImpairment(topology.id, id),
    onSuccess: invalidate,
    onError: (error) => toast.error('Remove failed', describeError(error, 'Request failed')),
  });

  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4 items-end">
        <Select label="Topology" value={topology.id} onChange={(e) => onSelect(e.target.value)} options={topologies.map((t) => ({ value: t.id, label: t.name }))} />
        <Select label="Target node" value={node} onChange={(e) => setNode(e.target.value)} options={nodeNames.map((name) => ({ value: name, label: name }))} />
        <Select label="Impairment" value={type} onChange={(e) => setType(e.target.value as ImpairmentCreate['type'])} options={IMPAIRMENTS.map((item) => ({ value: item.value, label: item.label }))} />
        {spec.param ? <Input label={spec.param.label} value={value} onChange={(e) => setValue(e.target.value)} placeholder={spec.param.placeholder} /> : <div />}
      </div>
      {canWrite && (
        <Button onClick={() => inject.mutate()} disabled={!node} loading={inject.isPending}>
          <Zap className="w-4 h-4" /> Inject
        </Button>
      )}

      <Table<ImpairmentResponse>
        columns={[
          { key: 'type', header: 'Type', render: (row) => <Badge variant="warning">{row.type}</Badge> },
          { key: 'target', header: 'Target', render: (row) => String((row.target as { node?: string }).node ?? '-') },
          {
            key: 'parameters',
            header: 'Parameters',
            render: (row) => (
              <code className="text-xs">
                {Object.entries(row.parameters)
                  .filter(([key]) => !key.startsWith('_'))
                  .map(([key, val]) => `${key}=${String(val)}`)
                  .join(', ') || '-'}
              </code>
            ),
          },
          {
            key: 'mode',
            header: 'Applied',
            render: (row) => {
              const applied = (row.parameters._applied ?? {}) as { mode?: string; errors?: string[] };
              return <Badge variant={applied.errors?.length ? 'danger' : 'info'}>{applied.mode ?? 'n/a'}</Badge>;
            },
          },
          { key: 'active', header: 'Status', render: (row) => <Badge variant={row.active ? 'success' : 'gray'}>{row.active ? 'active' : 'removed'}</Badge> },
          {
            key: 'actions',
            header: '',
            render: (row) =>
              canWrite && row.active ? (
                <Button variant="ghost" size="sm" onClick={() => clear.mutate(row.id)}>
                  <X className="w-4 h-4" /> Remove
                </Button>
              ) : null,
          },
        ]}
        data={impairments ?? []}
        keyField="id"
        emptyMessage="No impairments on this topology"
      />
    </div>
  );
}

function CreateTopologyModal({ onClose, onCreated }: { onClose: () => void; onCreated: () => void }) {
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [engine, setEngine] = useState<'docker' | 'mininet'>('docker');
  const [definition, setDefinition] = useState(JSON.stringify(TEMPLATE, null, 2));

  let parsed: Record<string, unknown> | null = null;
  let parseError: string | undefined;
  try {
    parsed = JSON.parse(definition) as Record<string, unknown>;
  } catch (error) {
    parseError = error instanceof Error ? error.message : 'Invalid JSON';
  }

  const mutation = useMutation({
    mutationFn: () => api.createSimulationTopology({ name: name.trim(), description: description.trim() || undefined, engine, topology_definition: parsed! }),
    onSuccess: () => {
      toast.success('Topology created');
      onCreated();
      onClose();
    },
    onError: (error) => toast.error('Could not create topology', describeError(error, 'Request failed')),
  });

  return (
    <Modal isOpen onClose={onClose} title="Create Simulation Topology" size="full">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim() && parsed) mutation.mutate();
        }}
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <Input label="Name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Branch office lab" required />
          <Select
            label="Engine"
            value={engine}
            onChange={(e) => setEngine(e.target.value as 'docker' | 'mininet')}
            options={[
              { value: 'docker', label: 'Docker (containers)' },
              { value: 'mininet', label: 'Mininet (SDN)' },
            ]}
          />
        </div>
        <Input label="Description (optional)" value={description} onChange={(e) => setDescription(e.target.value)} />
        <Textarea
          label="Topology definition (JSON)"
          value={definition}
          onChange={(e) => setDefinition(e.target.value)}
          rows={12}
          className="font-mono text-xs"
          error={parseError}
          helperText="nodes: [{name, type, image}], links: [{source, target}] — link endpoints must be node names."
        />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" disabled={!name.trim() || !parsed} loading={mutation.isPending}>Create</Button>
        </div>
      </form>
    </Modal>
  );
}
