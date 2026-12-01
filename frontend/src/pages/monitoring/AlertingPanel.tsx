import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Badge, Button, Card, Input, Select, Table } from '../../components/ui';
import { api } from '../../api/client';
import { toast } from '../../stores/toast';

/** Where alerts go (webhook/Slack) and planned maintenance that silences them. */
export function AlertingPanel() {
  const queryClient = useQueryClient();
  const { data: channels } = useQuery({ queryKey: ['channels'], queryFn: () => api.getChannels() });
  const { data: windows } = useQuery({ queryKey: ['maintenance'], queryFn: () => api.getMaintenance() });
  const [name, setName] = useState('');
  const [kind, setKind] = useState<'slack' | 'webhook'>('slack');
  const [url, setUrl] = useState('');
  const [minSeverity, setMinSeverity] = useState<'info' | 'warning' | 'critical'>('warning');
  const [windowName, setWindowName] = useState('');
  const [hours, setHours] = useState('2');

  const attempt = async (action: () => Promise<void>, failure: string) => {
    try {
      await action();
    } catch (error) {
      toast.error(failure, error instanceof Error ? error.message : undefined);
    }
  };

  const addChannel = () =>
    attempt(async () => {
      await api.createChannel({ name, kind, url, min_severity: minSeverity });
      setName('');
      setUrl('');
      toast.success('Channel added', 'The URL is stored encrypted and will not be shown again.');
      await queryClient.invalidateQueries({ queryKey: ['channels'] });
    }, 'Could not add channel');

  const testChannel = (id: string) =>
    attempt(async () => {
      const result = await api.testChannel(id);
      if (result.ok) toast.success('Test message sent');
      else toast.warning('Delivery failed', result.error ?? undefined);
    }, 'Test failed');

  const removeChannel = (id: string) =>
    attempt(async () => {
      await api.deleteChannel(id);
      await queryClient.invalidateQueries({ queryKey: ['channels'] });
    }, 'Could not delete channel');

  const addWindow = () =>
    attempt(async () => {
      const start = new Date();
      await api.createMaintenance({
        name: windowName,
        starts_at: start.toISOString(),
        ends_at: new Date(start.getTime() + Number(hours) * 3600_000).toISOString(),
      });
      setWindowName('');
      toast.success('Maintenance window started', 'Alerts are paused for all devices until it ends.');
      await queryClient.invalidateQueries({ queryKey: ['maintenance'] });
    }, 'Could not create window');

  const endWindow = (id: string) =>
    attempt(async () => {
      await api.deleteMaintenance(id);
      await queryClient.invalidateQueries({ queryKey: ['maintenance'] });
    }, 'Could not end window');

  return (
    <div className="space-y-6">
      <Card>
        <h3 className="mb-3 font-medium text-dark-900">Notification channels</h3>
        <Table
          columns={[
            { key: 'name', header: 'Name' },
            { key: 'kind', header: 'Type', render: (row) => <Badge variant="info">{row.kind}</Badge> },
            { key: 'host', header: 'Destination host' },
            { key: 'min_severity', header: 'From severity' },
            {
              key: 'actions',
              header: '',
              render: (row) => (
                <div className="flex gap-2">
                  <Button size="sm" variant="secondary" onClick={() => void testChannel(row.id)}>
                    Send test
                  </Button>
                  <Button size="sm" variant="ghost" className="text-red-600" onClick={() => void removeChannel(row.id)}>
                    Delete
                  </Button>
                </div>
              ),
            },
          ]}
          data={channels?.channels ?? []}
          keyField="id"
          emptyMessage="No channels yet: alerts only appear in this console."
        />
        <div className="mt-4 grid gap-3 sm:grid-cols-4">
          <Input label="Name" value={name} onChange={(event) => setName(event.target.value)} />
          <Select
            label="Type"
            value={kind}
            onChange={(event) => setKind(event.target.value as 'slack' | 'webhook')}
            options={[
              { value: 'slack', label: 'Slack / Mattermost' },
              { value: 'webhook', label: 'Generic webhook (JSON)' },
            ]}
          />
          <Input label="Webhook URL" type="password" autoComplete="off" value={url} onChange={(event) => setUrl(event.target.value)} />
          <Select
            label="Send from severity"
            value={minSeverity}
            onChange={(event) => setMinSeverity(event.target.value as 'info' | 'warning' | 'critical')}
            options={[
              { value: 'info', label: 'Info' },
              { value: 'warning', label: 'Warning' },
              { value: 'critical', label: 'Critical only' },
            ]}
          />
          <div className="sm:col-span-4">
            <Button onClick={() => void addChannel()} disabled={!name || !url}>
              Add channel
            </Button>
          </div>
        </div>
      </Card>

      <Card>
        <h3 className="mb-3 font-medium text-dark-900">Maintenance windows</h3>
        <Table
          columns={[
            { key: 'name', header: 'Name' },
            { key: 'scope', header: 'Scope', render: (row) => (row.node_id ? 'One device' : 'Everything') },
            { key: 'starts_at', header: 'Starts', render: (row) => new Date(row.starts_at).toLocaleString() },
            { key: 'ends_at', header: 'Ends', render: (row) => new Date(row.ends_at).toLocaleString() },
            {
              key: 'actions',
              header: '',
              render: (row) => (
                <Button size="sm" variant="ghost" onClick={() => void endWindow(row.id)}>
                  Delete
                </Button>
              ),
            },
          ]}
          data={windows?.windows ?? []}
          keyField="id"
          emptyMessage="No maintenance windows."
        />
        <div className="mt-4 grid gap-3 sm:grid-cols-3">
          <Input label="Reason" value={windowName} onChange={(event) => setWindowName(event.target.value)} />
          <Input label="Hours from now" type="number" min={1} max={720} value={hours} onChange={(event) => setHours(event.target.value)} />
          <div className="flex items-end">
            <Button onClick={() => void addWindow()} disabled={!windowName || Number(hours) < 1}>
              Pause alerts now
            </Button>
          </div>
        </div>
      </Card>
    </div>
  );
}
