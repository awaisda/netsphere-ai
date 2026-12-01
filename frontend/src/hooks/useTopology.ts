import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api/client';
import { toast } from '../stores/toast';
import type {
  ConnectionCreate,
  NodeCreate,
  NodeUpdate,
  PathResponse,
  TopologyFilters,
} from '../types/api';

/** Data hooks for the topology page (kept out of the canvas component file so fast refresh keeps working). */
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
