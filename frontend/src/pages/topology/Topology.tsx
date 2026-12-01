import { useCallback, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Card,
  Button,
  Badge,
  Table,
  Pagination,
  Input,
  Select,
  LoadingSpinner,
  Tabs,
  Modal,
} from '../../components/ui';
import {
  Plus,
  Search,
  Download,
  Edit,
  Trash2,
  Network,
  ExternalLink,
  RotateCcw,
  GitBranch,
  Link2,
} from 'lucide-react';
import { api } from '../../api/client';
import { SnmpPanel } from './SnmpPanel';
import { ConfigPanel } from './ConfigPanel';
import { DiscoverModal } from './DiscoverModal';
import { toast } from '../../stores/toast';
import type {
  NodeType,
  NodeStatus,
  NodeResponse,
  NodeDetailResponse,
  ConnectionCreate,
  ConnectionResponse,
  PathResponse,
} from '../../types/api';
import { TopologyCanvas } from '../../components/topology/TopologyCanvas';
import {
  useCreateNode,
  useUpdateNode,
  useDeleteNode,
  useCreateConnection,
  useDeleteConnection,
  useComputePath,
} from '../../hooks/useTopology';

const nodeTypes: NodeType[] = [
  'router',
  'switch',
  'server',
  'vm',
  'container',
  'vpc',
  'subnet',
  'gateway',
  'firewall',
  'cloud_resource',
];

const nodeStatuses: NodeStatus[] = ['online', 'offline', 'degraded', 'maintenance', 'unknown'];
const PAGE_SIZE = 20;

const statusVariant = (status: NodeStatus): 'success' | 'danger' | 'warning' | 'info' | 'gray' => {
  const map: Record<NodeStatus, 'success' | 'danger' | 'warning' | 'info' | 'gray'> = {
    online: 'success',
    offline: 'danger',
    degraded: 'warning',
    maintenance: 'info',
    unknown: 'gray',
  };
  return map[status] ?? 'gray';
};

const connectionVariant = (status: string): 'success' | 'danger' | 'warning' | 'gray' => {
  if (status === 'up') return 'success';
  if (status === 'down') return 'danger';
  if (status === 'degraded') return 'warning';
  return 'gray';
};

export default function Topology() {
  const [nodeTypeFilter, setNodeTypeFilter] = useState<'' | NodeType>('');
  const [statusFilter, setStatusFilter] = useState<'' | NodeStatus>('');
  const [search, setSearch] = useState('');
  const [activeTab, setActiveTab] = useState<'map' | 'list'>('map');
  const [page, setPage] = useState(1);

  const [detailNode, setDetailNode] = useState<NodeDetailResponse | null>(null);
  const [formNode, setFormNode] = useState<NodeResponse | null>(null);
  const [showNodeModal, setShowNodeModal] = useState(false);
  const [showConnectionModal, setShowConnectionModal] = useState(false);
  const [connectionSourceId, setConnectionSourceId] = useState('');
  const [connectionTargetId, setConnectionTargetId] = useState('');
  const [detailConnection, setDetailConnection] = useState<ConnectionResponse | null>(null);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [showDiscover, setShowDiscover] = useState(false);
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null);

  const [pathSource, setPathSource] = useState('');
  const [pathTarget, setPathTarget] = useState('');
  const [pathResult, setPathResult] = useState<PathResponse | null>(null);

  const filters = useMemo(
    () => ({
      node_types: nodeTypeFilter ? [nodeTypeFilter] : undefined,
      status: statusFilter ? [statusFilter] : undefined,
      include_connections: true,
    }),
    [nodeTypeFilter, statusFilter]
  );

  const { data: topology, isLoading, isFetching, refetch } = useQuery({
    queryKey: ['topology', filters],
    queryFn: () => api.getTopology(filters),
  });

  const createNodeMutation = useCreateNode();
  const updateNodeMutation = useUpdateNode();
  const deleteNodeMutation = useDeleteNode();
  const createConnectionMutation = useCreateConnection();
  const deleteConnectionMutation = useDeleteConnection();
  const computePathMutation = useComputePath();

  const filteredNodes = useMemo(() => {
    const nodes = topology?.nodes ?? [];
    const needle = search.trim().toLowerCase();
    if (!needle) return nodes;
    return nodes.filter((node) =>
      [node.name, node.management_ip, node.vendor, node.model, node.location]
        .filter(Boolean)
        .some((value) => String(value).toLowerCase().includes(needle))
    );
  }, [topology?.nodes, search]);

  const totalPages = Math.max(1, Math.ceil(filteredNodes.length / PAGE_SIZE));
  const currentPage = Math.min(page, totalPages);
  const pagedNodes = filteredNodes.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE);

  const topologyNodes = topology?.nodes;
  const nodeName = useCallback(
    (id: string) => topologyNodes?.find((node) => node.id === id)?.name ?? id.slice(0, 8),
    [topologyNodes]
  );

  const handleNodeClick = useCallback(async (node: NodeResponse) => {
    setSelectedNodeId(node.id);
    setSelectedEdgeId(null);
    try {
      const detail = await api.getNode(node.id);
      setDetailNode(detail);
    } catch (error) {
      toast.error('Could not load node', error instanceof Error ? error.message : undefined);
      setDetailNode({ ...node, connections: [] });
    }
  }, []);

  const handleEdgeClick = useCallback((connection: ConnectionResponse) => {
    setSelectedEdgeId(connection.id);
    setDetailConnection(connection);
  }, []);

  const handleConnectNodes = useCallback((sourceId: string, targetId: string) => {
    setConnectionSourceId(sourceId);
    setConnectionTargetId(targetId);
    setShowConnectionModal(true);
  }, []);

  const openCreateNode = () => {
    setFormNode(null);
    setShowNodeModal(true);
  };

  const openEditNode = (node: NodeResponse) => {
    setDetailNode(null);
    setFormNode(node);
    setShowNodeModal(true);
  };

  const openCreateConnection = (sourceId = '', targetId = '') => {
    setConnectionSourceId(sourceId);
    setConnectionTargetId(targetId);
    setShowConnectionModal(true);
  };

  const handleNodeSubmit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const raw = Object.fromEntries(new FormData(event.currentTarget).entries()) as Record<string, string>;

    const payload = {
      name: raw.name,
      node_type: raw.node_type as NodeType,
      vendor: raw.vendor || undefined,
      model: raw.model || undefined,
      os_version: raw.os_version || undefined,
      management_ip: raw.management_ip || undefined,
      location: raw.location || undefined,
      rack: raw.rack || undefined,
      labels: (raw.labels ?? '').split(',').map((label) => label.trim()).filter(Boolean),
    };

    if (formNode) {
      updateNodeMutation.mutate(
        { id: formNode.id, data: { ...payload, status: raw.status as NodeStatus } },
        {
          onSuccess: () => {
            setShowNodeModal(false);
            setFormNode(null);
          },
        }
      );
    } else {
      createNodeMutation.mutate(payload, {
        onSuccess: () => {
          setShowNodeModal(false);
        },
      });
    }
  };

  const handleConnectionSubmit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const raw = Object.fromEntries(new FormData(event.currentTarget).entries()) as Record<string, string>;

    const payload: ConnectionCreate = {
      source_node_id: raw.source_node_id,
      target_node_id: raw.target_node_id,
      connection_type: raw.connection_type as ConnectionCreate['connection_type'],
      source_interface: raw.source_interface || undefined,
      target_interface: raw.target_interface || undefined,
      bandwidth_mbps: raw.bandwidth_mbps ? Number(raw.bandwidth_mbps) : undefined,
      latency_ms: raw.latency_ms ? Number(raw.latency_ms) : undefined,
    };

    if (payload.source_node_id === payload.target_node_id) {
      toast.warning('Invalid connection', 'Source and target must be different nodes.');
      return;
    }

    createConnectionMutation.mutate(payload, {
      onSuccess: () => {
        setShowConnectionModal(false);
        setConnectionSourceId('');
        setConnectionTargetId('');
      },
    });
  };

  const handleComputePath = () => {
    if (!pathSource || !pathTarget) {
      toast.warning('Select endpoints', 'Choose both a source and a target node.');
      return;
    }
    computePathMutation.mutate(
      { source: pathSource, target: pathTarget },
      { onSuccess: (result) => setPathResult(result) }
    );
  };

  const nodeOptions = (topology?.nodes ?? []).map((node) => ({ value: node.id, label: node.name }));

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold text-dark-900">Network Topology</h1>
          <p className="text-dark-600">Visualize and manage your network infrastructure</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" onClick={() => setShowDiscover(true)}>
            <Search className="h-4 w-4" />
            Discover
          </Button>
          <Button variant="secondary" onClick={() => openCreateConnection()}>
            <Link2 className="h-4 w-4" />
            Add Connection
          </Button>
          <Button onClick={openCreateNode}>
            <Plus className="h-4 w-4" />
            Add Node
          </Button>
          <Button variant="ghost" onClick={() => void refetch()} disabled={isFetching}>
            <RotateCcw className={`h-4 w-4 ${isFetching ? 'animate-spin' : ''}`} />
            Refresh
          </Button>
        </div>
      </div>

      <Card className="p-4">
        <div className="flex flex-wrap items-end gap-4">
          <div className="min-w-[220px] flex-1">
            <Input
              placeholder="Search by name, IP, vendor, location..."
              leftIcon={<Search className="h-4 w-4" />}
              value={search}
              onChange={(event) => {
                setSearch(event.target.value);
                setPage(1);
              }}
            />
          </div>
          <div className="w-44">
            <Select
              label="Node Type"
              options={[{ value: '', label: 'All Types' }, ...nodeTypes.map((type) => ({ value: type, label: type }))]}
              value={nodeTypeFilter}
              onChange={(event) => {
                setNodeTypeFilter(event.target.value as '' | NodeType);
                setPage(1);
              }}
            />
          </div>
          <div className="w-44">
            <Select
              label="Status"
              options={[{ value: '', label: 'All Statuses' }, ...nodeStatuses.map((status) => ({ value: status, label: status }))]}
              value={statusFilter}
              onChange={(event) => {
                setStatusFilter(event.target.value as '' | NodeStatus);
                setPage(1);
              }}
            />
          </div>
          <Button
            variant="ghost"
            onClick={() => {
              setNodeTypeFilter('');
              setStatusFilter('');
              setSearch('');
              setPage(1);
            }}
          >
            Clear Filters
          </Button>
        </div>
      </Card>

      <Tabs
        tabs={[
          { id: 'map', label: 'Topology Map', icon: <Network className="h-4 w-4" /> },
          { id: 'list', label: 'Node List', icon: <ExternalLink className="h-4 w-4" /> },
        ]}
        activeTab={activeTab}
        onChange={(tab) => setActiveTab(tab as 'map' | 'list')}
      />

      {activeTab === 'map' && (
        <>
          <Card className="p-4">
            <div className="flex flex-wrap items-end gap-3">
              <div className="flex items-center gap-2 text-sm font-medium text-dark-700">
                <GitBranch className="h-4 w-4 text-primary-600" />
                Path Finder
              </div>
              <div className="w-52">
                <Select
                  options={[{ value: '', label: 'Source node' }, ...nodeOptions]}
                  value={pathSource}
                  onChange={(event) => setPathSource(event.target.value)}
                  aria-label="Path source"
                />
              </div>
              <div className="w-52">
                <Select
                  options={[{ value: '', label: 'Target node' }, ...nodeOptions]}
                  value={pathTarget}
                  onChange={(event) => setPathTarget(event.target.value)}
                  aria-label="Path target"
                />
              </div>
              <Button onClick={handleComputePath} loading={computePathMutation.isPending} disabled={!nodeOptions.length}>
                Compute Path
              </Button>
              <Button
                variant="ghost"
                onClick={() => {
                  setPathResult(null);
                  setPathSource('');
                  setPathTarget('');
                }}
              >
                Clear
              </Button>
            </div>
            {pathResult && (
              <div className="mt-3 rounded-lg border border-primary-200 bg-primary-50 p-3 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  {pathResult.path.map((nodeId, index) => (
                    <span key={`${nodeId}-${index}`} className="flex items-center gap-2">
                      {index > 0 && <span className="text-primary-400">→</span>}
                      <Badge variant="info">{nodeName(nodeId)}</Badge>
                    </span>
                  ))}
                </div>
                <p className="mt-2 text-dark-600">
                  {pathResult.hops} hop{pathResult.hops === 1 ? '' : 's'} · {pathResult.total_latency_ms} ms total latency ·{' '}
                  {pathResult.total_bandwidth_mbps} Mbps bottleneck
                </p>
              </div>
            )}
          </Card>

          <Card className="h-[calc(100vh-27rem)] min-h-[520px] p-0">
            {isLoading ? (
              <div className="flex h-full items-center justify-center">
                <LoadingSpinner size="lg" />
              </div>
            ) : topology && topology.nodes.length > 0 ? (
              <TopologyCanvas
                nodes={topology.nodes}
                edges={topology.edges}
                onNodeClick={handleNodeClick}
                onEdgeClick={handleEdgeClick}
                onConnectNodes={handleConnectNodes}
                selectedNodeId={selectedNodeId}
                selectedEdgeId={selectedEdgeId}
              />
            ) : (
              <div className="flex h-full items-center justify-center rounded-lg border-2 border-dashed border-dark-300 bg-dark-50">
                <div className="p-8 text-center">
                  <Network className="mx-auto mb-4 h-16 w-16 text-dark-300" />
                  <h3 className="mb-2 text-lg font-medium text-dark-900">No topology data</h3>
                  <p className="mb-4 text-dark-500">Create your first node to get started</p>
                  <Button onClick={openCreateNode}>
                    <Plus className="h-4 w-4" />
                    Add Node
                  </Button>
                </div>
              </div>
            )}
          </Card>
        </>
      )}

      {activeTab === 'list' && (
        <Card>
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-lg font-semibold text-dark-900">
              Nodes ({filteredNodes.length}
              {filteredNodes.length !== topology?.nodes.length ? ` of ${topology?.nodes.length ?? 0}` : ''})
            </h2>
            <div className="flex gap-2">
              <Button variant="ghost" size="sm" disabled>
                <Download className="h-4 w-4" />
                Export CSV
              </Button>
            </div>
          </div>
          <Table
            columns={[
              {
                key: 'name',
                header: 'Name',
                render: (row: NodeResponse) => (
                  <button
                    className="text-left font-medium text-primary-700 hover:underline"
                    onClick={() => handleNodeClick(row)}
                  >
                    {row.name}
                  </button>
                ),
              },
              {
                key: 'node_type',
                header: 'Type',
                render: (row: NodeResponse) => <Badge variant="info">{row.node_type}</Badge>,
              },
              { key: 'vendor', header: 'Vendor' },
              { key: 'model', header: 'Model' },
              {
                key: 'management_ip',
                header: 'Mgmt IP',
                render: (row: NodeResponse) => <span className="font-mono">{row.management_ip || '-'}</span>,
              },
              { key: 'location', header: 'Location' },
              {
                key: 'status',
                header: 'Status',
                render: (row: NodeResponse) => <Badge variant={statusVariant(row.status)}>{row.status}</Badge>,
              },
              {
                key: 'actions',
                header: 'Actions',
                render: (row: NodeResponse) => (
                  <div className="flex items-center gap-1">
                    <Button variant="ghost" size="sm" onClick={() => openEditNode(row)} aria-label={`Edit ${row.name}`}>
                      <Edit className="h-4 w-4" />
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => openCreateConnection(row.id)}
                      aria-label={`Connect ${row.name}`}
                    >
                      <Link2 className="h-4 w-4" />
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="text-red-600 hover:text-red-700"
                      aria-label={`Delete ${row.name}`}
                      onClick={() => {
                        if (window.confirm(`Delete node "${row.name}"? Its connections will also be removed.`)) {
                          deleteNodeMutation.mutate(row.id);
                        }
                      }}
                    >
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </div>
                ),
              },
            ]}
            data={pagedNodes}
            keyField="id"
            emptyMessage="No nodes match the current filters."
          />
          <Pagination currentPage={currentPage} totalPages={totalPages} onPageChange={setPage} />
        </Card>
      )}

      <DiscoverModal isOpen={showDiscover} onClose={() => setShowDiscover(false)} />

      {/* Node details */}
      <Modal
        isOpen={!!detailNode}
        onClose={() => {
          setDetailNode(null);
          setSelectedNodeId(null);
        }}
        title={detailNode?.name ?? 'Node details'}
        size="lg"
      >
        {detailNode && (
          <div className="space-y-5">
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <p className="text-sm font-medium text-dark-700">Type</p>
                <p className="capitalize text-dark-900">{detailNode.node_type}</p>
              </div>
              <div>
                <p className="text-sm font-medium text-dark-700">Status</p>
                <Badge variant={statusVariant(detailNode.status)}>{detailNode.status}</Badge>
              </div>
              <div>
                <p className="text-sm font-medium text-dark-700">Vendor</p>
                <p className="text-dark-900">{detailNode.vendor || '-'}</p>
              </div>
              <div>
                <p className="text-sm font-medium text-dark-700">Model</p>
                <p className="text-dark-900">{detailNode.model || '-'}</p>
              </div>
              <div>
                <p className="text-sm font-medium text-dark-700">OS Version</p>
                <p className="text-dark-900">{detailNode.os_version || '-'}</p>
              </div>
              <div>
                <p className="text-sm font-medium text-dark-700">Management IP</p>
                <p className="font-mono text-dark-900">{detailNode.management_ip || '-'}</p>
              </div>
              <div>
                <p className="text-sm font-medium text-dark-700">Location</p>
                <p className="text-dark-900">{detailNode.location || '-'}</p>
              </div>
              <div>
                <p className="text-sm font-medium text-dark-700">Rack</p>
                <p className="text-dark-900">{detailNode.rack || '-'}</p>
              </div>
            </div>

            <div>
              <h4 className="mb-2 font-medium text-dark-900">Connections ({detailNode.connections.length})</h4>
              <Table
                columns={[
                  { key: 'source_interface', header: 'Source IF' },
                  { key: 'target_interface', header: 'Target IF' },
                  {
                    key: 'connection_type',
                    header: 'Type',
                    render: (row: ConnectionResponse) => <Badge variant="info">{row.connection_type}</Badge>,
                  },
                  {
                    key: 'bandwidth_mbps',
                    header: 'Bandwidth',
                    render: (row: ConnectionResponse) => (row.bandwidth_mbps ? `${row.bandwidth_mbps} Mbps` : '-'),
                  },
                  {
                    key: 'latency_ms',
                    header: 'Latency',
                    render: (row: ConnectionResponse) => (row.latency_ms ? `${row.latency_ms} ms` : '-'),
                  },
                  {
                    key: 'status',
                    header: 'Status',
                    render: (row: ConnectionResponse) => (
                      <Badge variant={connectionVariant(row.status)}>{row.status}</Badge>
                    ),
                  },
                  {
                    key: 'actions',
                    header: '',
                    render: (row: ConnectionResponse) => (
                      <Button
                        variant="ghost"
                        size="sm"
                        className="text-red-600"
                        aria-label="Delete connection"
                        onClick={() => deleteConnectionMutation.mutate(row.id)}
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    ),
                  },
                ]}
                data={detailNode.connections}
                keyField="id"
                emptyMessage="No connections for this node."
              />
            </div>

            <SnmpPanel nodeId={detailNode.id} />

            <ConfigPanel nodeId={detailNode.id} />

            <div className="flex justify-end gap-2 border-t border-dark-200 pt-4">
              <Button variant="secondary" onClick={() => openCreateConnection(detailNode.id)}>
                <Link2 className="h-4 w-4" />
                Add Connection
              </Button>
              <Button onClick={() => openEditNode(detailNode)}>
                <Edit className="h-4 w-4" />
                Edit Node
              </Button>
            </div>
          </div>
        )}
      </Modal>

      {/* Connection details */}
      <Modal
        isOpen={!!detailConnection}
        onClose={() => {
          setDetailConnection(null);
          setSelectedEdgeId(null);
        }}
        title="Connection details"
        size="md"
      >
        {detailConnection && (
          <div className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <p className="text-sm font-medium text-dark-700">Source</p>
                <p className="text-dark-900">{nodeName(detailConnection.source_node_id)}</p>
                <p className="font-mono text-xs text-dark-500">{detailConnection.source_interface || 'any'}</p>
              </div>
              <div>
                <p className="text-sm font-medium text-dark-700">Target</p>
                <p className="text-dark-900">{nodeName(detailConnection.target_node_id)}</p>
                <p className="font-mono text-xs text-dark-500">{detailConnection.target_interface || 'any'}</p>
              </div>
              <div>
                <p className="text-sm font-medium text-dark-700">Type</p>
                <Badge variant="info">{detailConnection.connection_type}</Badge>
              </div>
              <div>
                <p className="text-sm font-medium text-dark-700">Status</p>
                <Badge variant={connectionVariant(detailConnection.status)}>{detailConnection.status}</Badge>
              </div>
              <div>
                <p className="text-sm font-medium text-dark-700">Bandwidth</p>
                <p className="text-dark-900">
                  {detailConnection.bandwidth_mbps ? `${detailConnection.bandwidth_mbps} Mbps` : '-'}
                </p>
              </div>
              <div>
                <p className="text-sm font-medium text-dark-700">Latency</p>
                <p className="text-dark-900">
                  {detailConnection.latency_ms ? `${detailConnection.latency_ms} ms` : '-'}
                </p>
              </div>
            </div>
            <div className="flex justify-end gap-2 border-t border-dark-200 pt-4">
              <Button
                variant="danger"
                onClick={() => {
                  const id = detailConnection.id;
                  if (window.confirm('Delete this connection?')) {
                    deleteConnectionMutation.mutate(id, {
                      onSuccess: () => {
                        setDetailConnection(null);
                        setSelectedEdgeId(null);
                      },
                    });
                  }
                }}
              >
                <Trash2 className="h-4 w-4" />
                Delete Connection
              </Button>
            </div>
          </div>
        )}
      </Modal>

      {/* Create / edit node */}
      <Modal
        isOpen={showNodeModal}
        onClose={() => {
          setShowNodeModal(false);
          setFormNode(null);
        }}
        title={formNode ? `Edit ${formNode.name}` : 'Create Node'}
        size="lg"
      >
        <form onSubmit={handleNodeSubmit} className="space-y-4">
          <Input label="Name" name="name" required defaultValue={formNode?.name} />
          <div className="grid gap-4 sm:grid-cols-2">
            <Select
              label="Node Type"
              name="node_type"
              required
              options={nodeTypes.map((type) => ({ value: type, label: type }))}
              defaultValue={formNode?.node_type ?? 'router'}
            />
            <Select
              label="Status"
              name="status"
              options={nodeStatuses.map((status) => ({ value: status, label: status }))}
              defaultValue={formNode?.status ?? 'unknown'}
            />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <Input label="Vendor" name="vendor" defaultValue={formNode?.vendor ?? ''} />
            <Input label="Model" name="model" defaultValue={formNode?.model ?? ''} />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <Input label="OS Version" name="os_version" defaultValue={formNode?.os_version ?? ''} />
            <Input
              label="Management IP"
              name="management_ip"
              placeholder="10.0.0.1"
              defaultValue={formNode?.management_ip ?? ''}
            />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <Input label="Location" name="location" defaultValue={formNode?.location ?? ''} />
            <Input label="Rack" name="rack" defaultValue={formNode?.rack ?? ''} />
          </div>
          <Input
            label="Labels"
            name="labels"
            placeholder="core, datacenter-a"
            helperText="Comma-separated labels"
            defaultValue={formNode?.labels?.join(', ') ?? ''}
          />
          <div className="flex gap-2 pt-4">
            <Button type="submit" className="flex-1" loading={createNodeMutation.isPending || updateNodeMutation.isPending}>
              {formNode ? 'Save Changes' : 'Create Node'}
            </Button>
            <Button
              type="button"
              variant="secondary"
              className="flex-1"
              onClick={() => {
                setShowNodeModal(false);
                setFormNode(null);
              }}
            >
              Cancel
            </Button>
          </div>
        </form>
      </Modal>

      {/* Create connection */}
      <Modal
        isOpen={showConnectionModal}
        onClose={() => {
          setShowConnectionModal(false);
          setConnectionSourceId('');
          setConnectionTargetId('');
        }}
        title="Create Connection"
        size="md"
      >
        <form onSubmit={handleConnectionSubmit} className="space-y-4">
          <Select
            label="Source Node"
            name="source_node_id"
            required
            options={[{ value: '', label: 'Select source node' }, ...nodeOptions]}
            defaultValue={connectionSourceId}
          />
          <Input label="Source Interface" name="source_interface" placeholder="eth0" />
          <Select
            label="Target Node"
            name="target_node_id"
            required
            options={[{ value: '', label: 'Select target node' }, ...nodeOptions]}
            defaultValue={connectionTargetId}
          />
          <Input label="Target Interface" name="target_interface" placeholder="eth0" />
          <Select
            label="Connection Type"
            name="connection_type"
            required
            options={[
              { value: 'ethernet', label: 'Ethernet' },
              { value: 'fiber', label: 'Fiber' },
              { value: 'wireless', label: 'Wireless' },
              { value: 'vpn', label: 'VPN' },
              { value: 'tunnel', label: 'Tunnel' },
              { value: 'logical', label: 'Logical' },
            ]}
            defaultValue="ethernet"
          />
          <div className="grid gap-4 sm:grid-cols-2">
            <Input label="Bandwidth (Mbps)" name="bandwidth_mbps" type="number" min={1} placeholder="1000" />
            <Input label="Latency (ms)" name="latency_ms" type="number" min={0} step="0.1" placeholder="1" />
          </div>
          <div className="flex gap-2 pt-4">
            <Button type="submit" className="flex-1" loading={createConnectionMutation.isPending}>
              Create Connection
            </Button>
            <Button
              type="button"
              variant="secondary"
              className="flex-1"
              onClick={() => {
                setShowConnectionModal(false);
                setConnectionSourceId('');
                setConnectionTargetId('');
              }}
            >
              Cancel
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
