import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ReactFlow,
  ReactFlowProvider,
  Background,
  BackgroundVariant,
  Controls,
  MiniMap,
  Panel,
  Handle,
  Position,
  BaseEdge,
  useNodesState,
  useEdgesState,
  useReactFlow,
  getBezierPath,
  MarkerType,
  type Node,
  type Edge,
  type NodeProps,
  type EdgeProps,
  type OnConnect,
  type ReactFlowInstance,
} from '@xyflow/react';
import {
  Server,
  Wifi,
  Database,
  Shield,
  Cloud,
  Cpu,
  HardDrive,
  Globe,
  WifiOff,
  AlertTriangle,
  CheckCircle,
  Settings,
  HelpCircle,
  ZoomIn,
  ZoomOut,
  Maximize2,
  Move,
} from 'lucide-react';
import { clsx } from 'clsx';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { Button, Tooltip } from '../ui';
import { toast } from '../../stores/toast';
import { api } from '../../api/client';
import type {
  NodeResponse,
  ConnectionResponse,
  NodeType,
  NodeStatus,
  ConnectionType,
  TopologyFilters,
  NodeCreate,
  NodeUpdate,
  ConnectionCreate,
  PathResponse,
} from '../../types/api';

/* -------------------------------------------------------------------------- */
/*                              Presentation config                           */
/* -------------------------------------------------------------------------- */

type IconComponent = React.ComponentType<{ className?: string; style?: React.CSSProperties }>;

const nodeTypeConfig: Record<NodeType, { icon: IconComponent; color: string; label: string }> = {
  router: { icon: Wifi, color: '#3b82f6', label: 'Router' },
  switch: { icon: Cpu, color: '#8b5cf6', label: 'Switch' },
  server: { icon: Server, color: '#10b981', label: 'Server' },
  vm: { icon: HardDrive, color: '#f59e0b', label: 'VM' },
  container: { icon: Database, color: '#ec4899', label: 'Container' },
  vpc: { icon: Cloud, color: '#06b6d4', label: 'VPC' },
  subnet: { icon: Globe, color: '#6366f1', label: 'Subnet' },
  gateway: { icon: Wifi, color: '#84cc16', label: 'Gateway' },
  firewall: { icon: Shield, color: '#ef4444', label: 'Firewall' },
  cloud_resource: { icon: Cloud, color: '#64748b', label: 'Cloud Resource' },
};

const statusConfig: Record<NodeStatus, { color: string; icon: IconComponent; label: string }> = {
  online: { color: '#10b981', icon: CheckCircle, label: 'Online' },
  offline: { color: '#ef4444', icon: WifiOff, label: 'Offline' },
  degraded: { color: '#f59e0b', icon: AlertTriangle, label: 'Degraded' },
  maintenance: { color: '#3b82f6', icon: Settings, label: 'Maintenance' },
  unknown: { color: '#64748b', icon: HelpCircle, label: 'Unknown' },
};

const connectionColors: Record<ConnectionType, string> = {
  ethernet: '#3b82f6',
  fiber: '#8b5cf6',
  wireless: '#10b981',
  vpn: '#f59e0b',
  tunnel: '#ec4899',
  logical: '#94a3b8',
};

const NODE_WIDTH = 220;
const NODE_HEIGHT = 96;

/* -------------------------------------------------------------------------- */
/*                                  Custom node                               */
/* -------------------------------------------------------------------------- */

type TopologyNodeData = {
  node: NodeResponse;
};

type TopologyRFNode = Node<TopologyNodeData, 'topology'>;

type TopologyEdgeData = {
  connection: ConnectionResponse;
};

type TopologyRFEdge = Edge<TopologyEdgeData, 'topology'>;

const TopologyNode = ({ data, selected }: NodeProps<TopologyRFNode>) => {
  const node = data.node;
  const config = nodeTypeConfig[node.node_type] ?? nodeTypeConfig.cloud_resource;
  const status = statusConfig[node.status] ?? statusConfig.unknown;
  const Icon = config.icon;
  const StatusIcon = status.icon;

  return (
    <div
      className={clsx(
        'rounded-xl border bg-white shadow-sm transition-shadow',
        selected ? 'border-primary-500 shadow-lg ring-2 ring-primary-500/30' : 'border-dark-200 hover:shadow-md'
      )}
      style={{ width: NODE_WIDTH }}
    >
      <Handle
        type="target"
        position={Position.Left}
        className="!h-3 !w-3 !border-2 !border-white !bg-primary-500"
      />

      <div className="flex items-center gap-3 p-3">
        <div
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg"
          style={{ backgroundColor: `${config.color}1a` }}
        >
          <Icon className="h-5 w-5" style={{ color: config.color }} />
        </div>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold text-dark-900" title={node.name}>
            {node.name}
          </p>
          <p className="text-xs capitalize text-dark-500">{config.label}</p>
        </div>
        <Tooltip content={status.label}>
          <span
            className="flex h-6 w-6 items-center justify-center rounded-full"
            style={{ backgroundColor: `${status.color}1a` }}
            aria-label={`Status: ${status.label}`}
          >
            <StatusIcon className="h-3.5 w-3.5" style={{ color: status.color }} />
          </span>
        </Tooltip>
      </div>

      <div className="space-y-1 border-t border-dark-100 px-3 py-2 text-xs">
        <div className="flex items-center gap-1.5 text-dark-600">
          <Globe className="h-3 w-3 shrink-0" />
          <span className="truncate font-mono">{node.management_ip || 'No management IP'}</span>
        </div>
        <div className="flex items-center justify-between gap-2 text-dark-500">
          <span className="truncate">
            {node.vendor || 'Unknown vendor'}
            {node.model ? ` · ${node.model}` : ''}
          </span>
          {node.location && <span className="shrink-0 truncate">{node.location}</span>}
        </div>
      </div>

      <Handle
        type="source"
        position={Position.Right}
        className="!h-3 !w-3 !border-2 !border-white !bg-primary-500"
      />
    </div>
  );
};

/* -------------------------------------------------------------------------- */
/*                                  Custom edge                               */
/* -------------------------------------------------------------------------- */

const TopologyEdge = ({ id, data, selected, ...rest }: EdgeProps<TopologyRFEdge>) => {
  const connection = data?.connection;
  const color = connection ? connectionColors[connection.connection_type] ?? '#94a3b8' : '#94a3b8';
  const [path] = getBezierPath(rest);

  return (
    <BaseEdge
      id={id}
      path={path}
      interactionWidth={20}
      style={{
        stroke: selected ? '#0ea5e9' : color,
        strokeWidth: selected ? 3 : 2,
        strokeDasharray: connection?.connection_type === 'logical' ? '6 6' : undefined,
      }}
    />
  );
};

/* -------------------------------------------------------------------------- */
/*                                    Layout                                  */
/* -------------------------------------------------------------------------- */

const ringByType: Record<NodeType, number> = {
  router: 0,
  switch: 0,
  gateway: 1,
  firewall: 1,
  vpc: 2,
  subnet: 2,
  server: 3,
  vm: 3,
  container: 3,
  cloud_resource: 3,
};

function computeLayout(nodes: NodeResponse[]): Map<string, { x: number; y: number }> {
  const rings: NodeResponse[][] = [[], [], [], []];

  for (const node of nodes) {
    const ring = ringByType[node.node_type] ?? 3;
    rings[Math.min(ring, rings.length - 1)].push(node);
  }

  const positions = new Map<string, { x: number; y: number }>();

  rings.forEach((ringNodes, ringIndex) => {
    if (ringNodes.length === 0) return;

    // Multiple core devices are spread on a small circle instead of overlapping.
    const radius = ringIndex === 0 ? (ringNodes.length > 1 ? 180 : 0) : ringIndex * 300;
    const angleStep = (2 * Math.PI) / ringNodes.length;

    ringNodes.forEach((node, index) => {
      const angle = index * angleStep - Math.PI / 2;
      positions.set(node.id, {
        x: Math.cos(angle) * radius - NODE_WIDTH / 2,
        y: Math.sin(angle) * radius - NODE_HEIGHT / 2,
      });
    });
  });

  return positions;
}

/* -------------------------------------------------------------------------- */
/*                                  Canvas                                    */
/* -------------------------------------------------------------------------- */

export interface TopologyCanvasProps {
  nodes: NodeResponse[];
  edges: ConnectionResponse[];
  onNodeClick?: (node: NodeResponse) => void;
  onEdgeClick?: (edge: ConnectionResponse) => void;
  onConnectNodes?: (sourceId: string, targetId: string) => void;
  selectedNodeId?: string | null;
  selectedEdgeId?: string | null;
  className?: string;
}

const nodeTypes = { topology: TopologyNode };
const edgeTypes = { topology: TopologyEdge };

interface FlowProps extends TopologyCanvasProps {
  onInit?: (instance: ReactFlowInstance<TopologyRFNode, TopologyRFEdge>) => void;
}

const Flow = ({
  nodes: domainNodes,
  edges: domainEdges,
  onNodeClick,
  onEdgeClick,
  onConnectNodes,
  selectedNodeId,
  selectedEdgeId,
  onInit,
}: FlowProps) => {
  const [nodes, setNodes, onNodesChange] = useNodesState<TopologyRFNode>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<TopologyRFEdge>([]);
  const { fitView, zoomIn, zoomOut, setViewport } = useReactFlow<TopologyRFNode, TopologyRFEdge>();
  const [hasFitted, setHasFitted] = useState(false);

  const layout = useMemo(() => computeLayout(domainNodes), [domainNodes]);

  useEffect(() => {
    setNodes((current) => {
      const existing = new Map(current.map((node) => [node.id, node]));
      return domainNodes.map((node) => {
        const previous = existing.get(node.id);
        return {
          id: node.id,
          type: 'topology' as const,
          position: previous?.position ?? layout.get(node.id) ?? { x: 0, y: 0 },
          data: { node },
          selected: node.id === selectedNodeId,
        };
      });
    });
  }, [domainNodes, layout, selectedNodeId, setNodes]);

  useEffect(() => {
    setEdges(
      domainEdges.map((connection) => ({
        id: connection.id,
        type: 'topology' as const,
        source: connection.source_node_id,
        target: connection.target_node_id,
        data: { connection },
        selected: connection.id === selectedEdgeId,
        markerEnd: {
          type: MarkerType.ArrowClosed,
          color: connectionColors[connection.connection_type] ?? '#94a3b8',
          width: 16,
          height: 16,
        },
      }))
    );
  }, [domainEdges, selectedEdgeId, setEdges]);

  useEffect(() => {
    if (hasFitted || domainNodes.length === 0) return;
    setHasFitted(true);
    const timeout = setTimeout(() => {
      void fitView({ padding: 0.2, duration: 400 });
    }, 100);
    return () => clearTimeout(timeout);
  }, [domainNodes.length, hasFitted, fitView]);

  const handleConnect: OnConnect = useCallback(
    (connection) => {
      if (connection.source && connection.target) {
        onConnectNodes?.(connection.source, connection.target);
      }
    },
    [onConnectNodes]
  );

  const handleNodeClick = useCallback(
    (_: React.MouseEvent, node: TopologyRFNode) => onNodeClick?.(node.data.node),
    [onNodeClick]
  );

  const handleEdgeClick = useCallback(
    (_: React.MouseEvent, edge: TopologyRFEdge) => {
      if (edge.data?.connection) onEdgeClick?.(edge.data.connection);
    },
    [onEdgeClick]
  );

  return (
    <ReactFlow<TopologyRFNode, TopologyRFEdge>
      nodes={nodes}
      edges={edges}
      onNodesChange={onNodesChange}
      onEdgesChange={onEdgesChange}
      onConnect={handleConnect}
      onNodeClick={handleNodeClick}
      onEdgeClick={handleEdgeClick}
      nodeTypes={nodeTypes}
      edgeTypes={edgeTypes}
      onInit={onInit}
      fitView={false}
      minZoom={0.1}
      maxZoom={2.5}
      nodesDraggable
      nodesConnectable
      elementsSelectable
      panOnScroll
      selectionOnDrag
      proOptions={{ hideAttribution: true }}
      className="bg-dark-50"
    >
      <Background variant={BackgroundVariant.Dots} color="#cbd5e1" gap={20} size={1.5} />
      <Controls
        position="bottom-right"
        showZoom={false}
        showFitView={false}
        showInteractive={false}
        className="!shadow-md"
      />
      <MiniMap
        pannable
        zoomable
        nodeColor={(node) => {
          const data = node.data as TopologyNodeData;
          return nodeTypeConfig[data.node.node_type]?.color ?? '#64748b';
        }}
        maskColor="rgba(15, 23, 42, 0.08)"
        className="!bottom-4 !right-4 !border !border-dark-200 !shadow-md"
      />

      <Panel position="top-right" className="flex flex-col gap-1 rounded-lg border border-dark-200 bg-white/95 p-1 shadow-md backdrop-blur">
        <Tooltip content="Zoom in" position="left">
          <Button variant="ghost" size="sm" className="h-8 w-8 p-0" onClick={() => void zoomIn({ duration: 200 })} aria-label="Zoom in">
            <ZoomIn className="h-4 w-4" />
          </Button>
        </Tooltip>
        <Tooltip content="Zoom out" position="left">
          <Button variant="ghost" size="sm" className="h-8 w-8 p-0" onClick={() => void zoomOut({ duration: 200 })} aria-label="Zoom out">
            <ZoomOut className="h-4 w-4" />
          </Button>
        </Tooltip>
        <Tooltip content="Fit view" position="left">
          <Button variant="ghost" size="sm" className="h-8 w-8 p-0" onClick={() => void fitView({ padding: 0.2, duration: 300 })} aria-label="Fit view">
            <Maximize2 className="h-4 w-4" />
          </Button>
        </Tooltip>
        <Tooltip content="Reset view" position="left">
          <Button
            variant="ghost"
            size="sm"
            className="h-8 w-8 p-0"
            onClick={() => void setViewport({ x: 0, y: 0, zoom: 1 }, { duration: 300 })}
            aria-label="Reset view"
          >
            <Move className="h-4 w-4" />
          </Button>
        </Tooltip>
      </Panel>

      <Panel position="bottom-left" className="max-w-xs rounded-lg border border-dark-200 bg-white/95 p-3 shadow-md backdrop-blur">
        <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-dark-500">Node Types</p>
        <div className="grid grid-cols-2 gap-1.5 text-xs">
          {Object.entries(nodeTypeConfig).map(([key, config]) => {
            const Icon = config.icon;
            return (
              <div key={key} className="flex items-center gap-1.5">
                <span
                  className="flex h-4 w-4 items-center justify-center rounded"
                  style={{ backgroundColor: `${config.color}1a` }}
                >
                  <Icon className="h-2.5 w-2.5" style={{ color: config.color }} />
                </span>
                <span className="text-dark-600">{config.label}</span>
              </div>
            );
          })}
        </div>
        <p className="mb-2 mt-3 border-t border-dark-100 pt-2 text-xs font-semibold uppercase tracking-wide text-dark-500">
          Status
        </p>
        <div className="flex flex-wrap gap-2 text-xs">
          {Object.entries(statusConfig).map(([key, config]) => (
            <span key={key} className="flex items-center gap-1">
              <span className="h-2 w-2 rounded-full" style={{ backgroundColor: config.color }} />
              <span className="text-dark-600">{config.label}</span>
            </span>
          ))}
        </div>
      </Panel>
    </ReactFlow>
  );
};

export const TopologyCanvas = ({ className, ...props }: TopologyCanvasProps) => (
  <div className={clsx('h-full w-full', className)}>
    <ReactFlowProvider>
      <Flow {...props} />
    </ReactFlowProvider>
  </div>
);

/* -------------------------------------------------------------------------- */
/*                               Data hooks                                   */
/* -------------------------------------------------------------------------- */

export const useTopologyData = (filters?: TopologyFilters) =>
  useQuery({
    queryKey: ['topology', filters],
    queryFn: () => api.getTopology(filters),
  });

const notifyError = (title: string) => (error: unknown) => {
  const detail =
    (error as { response?: { data?: { detail?: string } } })?.response?.data?.detail ??
    (error instanceof Error ? error.message : 'Unknown error');
  toast.error(title, detail);
};

export const useCreateNode = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data: NodeCreate) => api.createNode(data),
    onSuccess: (node) => {
      toast.success('Node created', node.name);
      void queryClient.invalidateQueries({ queryKey: ['topology'] });
    },
    onError: notifyError('Failed to create node'),
  });
};

export const useUpdateNode = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: NodeUpdate }) => api.updateNode(id, data),
    onSuccess: (node) => {
      toast.success('Node updated', node.name);
      void queryClient.invalidateQueries({ queryKey: ['topology'] });
    },
    onError: notifyError('Failed to update node'),
  });
};

export const useDeleteNode = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.deleteNode(id),
    onSuccess: () => {
      toast.success('Node deleted');
      void queryClient.invalidateQueries({ queryKey: ['topology'] });
    },
    onError: notifyError('Failed to delete node'),
  });
};

export const useCreateConnection = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data: ConnectionCreate) => api.createConnection(data),
    onSuccess: () => {
      toast.success('Connection created');
      void queryClient.invalidateQueries({ queryKey: ['topology'] });
    },
    onError: notifyError('Failed to create connection'),
  });
};

export const useDeleteConnection = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.deleteConnection(id),
    onSuccess: () => {
      toast.success('Connection deleted');
      void queryClient.invalidateQueries({ queryKey: ['topology'] });
    },
    onError: notifyError('Failed to delete connection'),
  });
};

export const useComputePath = () => {
  return useMutation<PathResponse, unknown, { source: string; target: string; algorithm?: 'dijkstra' | 'bfs' | 'astar' }>({
    mutationFn: ({ source, target, algorithm }) => api.computePath(source, target, algorithm),
    onError: notifyError('Path computation failed'),
  });
};
