import { Card, Button, Badge, Table, Tabs, LoadingSpinner, Modal, Input, Select, Alert } from '../../components/ui';
import { Plus, Cloud as CloudIcon, Globe, RefreshCw, Trash2, Eye } from 'lucide-react';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../../api/client';
import { toast } from '../../stores/toast';
import { describeError, useAuth } from '../../stores/auth';
import type { CloudProviderCreate, CloudProviderResponse, CloudResourceResponse, UUID } from '../../types/api';

export default function CloudPage() {
  const queryClient = useQueryClient();
  const { hasPermission } = useAuth();
  const canWrite = hasPermission('cloud', 'write');
  const [activeTab, setActiveTab] = useState('providers');
  const [showAdd, setShowAdd] = useState(false);
  const [selectedProvider, setSelectedProvider] = useState<UUID | ''>('');

  const { data: providers, isLoading: providersLoading } = useQuery({
    queryKey: ['cloud', 'providers'],
    queryFn: () => api.getCloudProviders(),
  });

  const providerId = selectedProvider || providers?.[0]?.id || '';
  const { data: resources, isLoading: resourcesLoading } = useQuery({
    queryKey: ['cloud', 'resources', providerId],
    queryFn: () => api.getCloudResources(providerId as UUID, { page_size: 100 }),
    enabled: !!providerId,
  });

  const sync = useMutation({
    mutationFn: (id: UUID) => api.syncCloudProvider(id),
    onSuccess: (summary, id) => {
      toast.success('Sync completed', `${summary.total} resources (${summary.created} new, ${summary.updated} updated, ${summary.removed} removed)`);
      queryClient.invalidateQueries({ queryKey: ['cloud', 'resources', id] });
    },
    onError: (error) => toast.error('Sync failed', describeError(error, 'Request failed')),
  });

  const remove = useMutation({
    mutationFn: (id: UUID) => api.deleteCloudProvider(id),
    onSuccess: () => {
      toast.success('Provider removed');
      setSelectedProvider('');
      queryClient.invalidateQueries({ queryKey: ['cloud'] });
    },
    onError: (error) => toast.error('Delete failed', describeError(error, 'Request failed')),
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-dark-900">Cloud Integration</h1>
          <p className="text-dark-600">Manage cloud provider connections and synchronize resources</p>
        </div>
        {canWrite && <Button onClick={() => setShowAdd(true)}><Plus className="w-4 h-4" /> Add Provider</Button>}
      </div>

      <Tabs
        tabs={[
          { id: 'providers', label: 'Providers', icon: <CloudIcon className="w-4 h-4" /> },
          { id: 'resources', label: 'Resources', icon: <Globe className="w-4 h-4" /> },
        ]}
        activeTab={activeTab}
        onChange={setActiveTab}
      />

      {activeTab === 'providers' && (
        <Card>
          {providersLoading ? (
            <LoadingSpinner />
          ) : (
            <Table<CloudProviderResponse>
              columns={[
                { key: 'name', header: 'Name', render: (row) => <span className="font-medium">{row.name}</span> },
                { key: 'provider_type', header: 'Type', render: (row) => <Badge variant="info">{row.provider_type}</Badge> },
                { key: 'region', header: 'Region', render: (row) => row.region || '-' },
                { key: 'is_simulated', header: 'Mode', render: (row) => <Badge variant={row.is_simulated ? 'info' : 'success'}>{row.is_simulated ? 'Simulated' : 'Live'}</Badge> },
                { key: 'is_active', header: 'Status', render: (row) => <Badge variant={row.is_active ? 'success' : 'gray'}>{row.is_active ? 'Active' : 'Inactive'}</Badge> },
                {
                  key: 'actions',
                  header: '',
                  render: (row) => (
                    <div className="flex items-center gap-1">
                      {canWrite && (
                        <Button variant="ghost" size="sm" onClick={() => sync.mutate(row.id)} loading={sync.isPending && sync.variables === row.id}>
                          <RefreshCw className="w-4 h-4" /> Sync
                        </Button>
                      )}
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => {
                          setSelectedProvider(row.id);
                          setActiveTab('resources');
                        }}
                      >
                        <Eye className="w-4 h-4" /> Resources
                      </Button>
                      {canWrite && (
                        <Button
                          variant="ghost"
                          size="sm"
                          className="text-red-600"
                          aria-label={`Delete ${row.name}`}
                          onClick={() => {
                            if (window.confirm(`Remove provider "${row.name}" and its synced inventory?`)) remove.mutate(row.id);
                          }}
                        >
                          <Trash2 className="w-4 h-4" />
                        </Button>
                      )}
                    </div>
                  ),
                },
              ]}
              data={providers || []}
              keyField="id"
              emptyMessage="No cloud providers configured. Add a simulated provider to try it out."
            />
          )}
        </Card>
      )}

      {activeTab === 'resources' && (
        <Card>
          {!providers?.length ? (
            <p className="text-sm text-dark-500 py-6 text-center">Add a provider first.</p>
          ) : (
            <div className="space-y-4">
              <div className="flex flex-col sm:flex-row sm:items-end gap-3">
                <div className="sm:w-72">
                  <Select
                    label="Provider"
                    value={providerId}
                    onChange={(e) => setSelectedProvider(e.target.value)}
                    options={providers.map((provider) => ({ value: provider.id, label: provider.name }))}
                  />
                </div>
                {canWrite && providerId && (
                  <Button variant="secondary" onClick={() => sync.mutate(providerId as UUID)} loading={sync.isPending}>
                    <RefreshCw className="w-4 h-4" /> Sync now
                  </Button>
                )}
              </div>
              {resourcesLoading ? (
                <LoadingSpinner />
              ) : (
                <Table<CloudResourceResponse>
                  columns={[
                    { key: 'name', header: 'Name', render: (row) => <span className="font-medium">{row.name || row.resource_id}</span> },
                    { key: 'resource_type', header: 'Type', render: (row) => <Badge variant="info">{row.resource_type}</Badge> },
                    { key: 'resource_id', header: 'ID', render: (row) => <code className="text-xs">{row.resource_id}</code> },
                    { key: 'region', header: 'Region', render: (row) => row.region || '-' },
                    { key: 'last_synced_at', header: 'Last sync', render: (row) => new Date(row.last_synced_at).toLocaleString() },
                  ]}
                  data={resources?.items || []}
                  keyField="id"
                  emptyMessage="No resources yet. Run a sync to discover the provider's inventory."
                />
              )}
            </div>
          )}
        </Card>
      )}

      {showAdd && (
        <AddProviderModal
          onClose={() => setShowAdd(false)}
          onCreated={(provider) => {
            queryClient.invalidateQueries({ queryKey: ['cloud', 'providers'] });
            setSelectedProvider(provider.id);
          }}
        />
      )}
    </div>
  );
}

function AddProviderModal({ onClose, onCreated }: { onClose: () => void; onCreated: (provider: CloudProviderResponse) => void }) {
  const [name, setName] = useState('');
  const [providerType, setProviderType] = useState<CloudProviderCreate['provider_type']>('aws');
  const [region, setRegion] = useState('us-east-1');
  const [credentialsRef, setCredentialsRef] = useState('');
  const [simulated, setSimulated] = useState(true);

  const mutation = useMutation({
    mutationFn: () =>
      api.createCloudProvider({
        name: name.trim(),
        provider_type: providerType,
        region: region.trim() || undefined,
        credentials_ref: credentialsRef.trim() || undefined,
        is_simulated: simulated || providerType === 'simulated',
        config: {},
      }),
    onSuccess: (provider) => {
      toast.success('Provider added', simulated ? 'Click Sync to generate a simulated inventory.' : 'Click Sync to discover resources.');
      onCreated(provider);
      onClose();
    },
    onError: (error) => toast.error('Could not add provider', describeError(error, 'Request failed')),
  });

  return (
    <Modal isOpen onClose={onClose} title="Add Cloud Provider" size="lg">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) mutation.mutate();
        }}
      >
        <Input label="Name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Production AWS" required />
        <div className="grid gap-4 sm:grid-cols-2">
          <Select
            label="Provider"
            value={providerType}
            onChange={(e) => setProviderType(e.target.value as CloudProviderCreate['provider_type'])}
            options={[
              { value: 'aws', label: 'AWS' },
              { value: 'azure', label: 'Azure' },
              { value: 'gcp', label: 'Google Cloud' },
              { value: 'simulated', label: 'Simulated' },
            ]}
          />
          <Input label="Region" value={region} onChange={(e) => setRegion(e.target.value)} />
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={simulated || providerType === 'simulated'} disabled={providerType === 'simulated'} onChange={(e) => setSimulated(e.target.checked)} />
          Simulated mode (generates a realistic inventory, no cloud API calls)
        </label>
        {!simulated && providerType !== 'simulated' && (
          <>
            <Input
              label="Credentials reference"
              value={credentialsRef}
              onChange={(e) => setCredentialsRef(e.target.value)}
              placeholder="e.g. env:AWS or vault:secret/cloud/aws"
              helperText="A pointer to where the server reads credentials. Never paste access keys here."
            />
            <Alert variant="info">
              <p className="text-sm">
                Live sync uses the server's configured credentials (AWS_*, AZURE_*, GOOGLE_APPLICATION_CREDENTIALS) and the
                provider SDK installed on the backend.
              </p>
            </Alert>
          </>
        )}
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" disabled={!name.trim()} loading={mutation.isPending}>Add Provider</Button>
        </div>
      </form>
    </Modal>
  );
}
