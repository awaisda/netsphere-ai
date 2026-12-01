import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Input, Select } from '../../components/ui';
import { api } from '../../api/client';
import { toast } from '../../stores/toast';

/** SNMP credentials (write-only, stored encrypted) and an on-demand poll for one node. */
export function SnmpPanel({ nodeId }: { nodeId: string }) {
  const queryClient = useQueryClient();
  const { data: snmp, refetch } = useQuery({
    queryKey: ['node-snmp', nodeId],
    queryFn: () => api.getNodeSnmp(nodeId),
  });
  const [editing, setEditing] = useState(false);
  const [version, setVersion] = useState<'2c' | '3'>('2c');
  const [community, setCommunity] = useState('');
  const [username, setUsername] = useState('');
  const [authKey, setAuthKey] = useState('');
  const [privKey, setPrivKey] = useState('');
  const [busy, setBusy] = useState(false);

  const save = async () => {
    setBusy(true);
    try {
      await api.setNodeSnmp(nodeId, {
        version,
        ...(version === '2c'
          ? { community }
          : { username, auth_key: authKey || undefined, priv_key: privKey || undefined }),
      });
      setCommunity('');
      setAuthKey('');
      setPrivKey('');
      setEditing(false);
      await refetch();
      toast.success('SNMP credentials saved', 'Stored encrypted; they are never shown again.');
    } catch (error) {
      toast.error('Could not save SNMP settings', error instanceof Error ? error.message : undefined);
    } finally {
      setBusy(false);
    }
  };

  const poll = async () => {
    setBusy(true);
    try {
      const result = await api.pollNode(nodeId);
      if (result.reachable) {
        toast.success(
          'Poll complete',
          `${result.metrics_recorded} metrics recorded, ${result.links_discovered} new links discovered.`
        );
      } else {
        toast.warning('Device did not answer', result.error ?? undefined);
      }
      void queryClient.invalidateQueries({ queryKey: ['topology'] });
    } catch (error) {
      toast.error('Poll failed', error instanceof Error ? error.message : undefined);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="rounded-lg border border-dark-200 p-4">
      <div className="flex items-center justify-between">
        <h4 className="font-medium text-dark-900">
          SNMP monitoring {snmp?.configured ? `(v${snmp.version} configured)` : '(not configured)'}
        </h4>
        <div className="flex gap-2">
          <Button variant="secondary" size="sm" onClick={() => setEditing((value) => !value)}>
            {snmp?.configured ? 'Change credentials' : 'Configure'}
          </Button>
          <Button size="sm" onClick={() => void poll()} disabled={busy || !snmp?.configured}>
            Poll now
          </Button>
        </div>
      </div>
      {editing && (
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <Select
            label="Version"
            value={version}
            onChange={(event) => setVersion(event.target.value as '2c' | '3')}
            options={[
              { value: '2c', label: 'SNMP v2c' },
              { value: '3', label: 'SNMP v3' },
            ]}
          />
          {version === '2c' ? (
            <Input
              label="Community"
              type="password"
              autoComplete="off"
              value={community}
              onChange={(event) => setCommunity(event.target.value)}
            />
          ) : (
            <>
              <Input label="Username" value={username} onChange={(event) => setUsername(event.target.value)} />
              <Input
                label="Auth key (SHA, min 8 chars)"
                type="password"
                autoComplete="off"
                value={authKey}
                onChange={(event) => setAuthKey(event.target.value)}
              />
              <Input
                label="Privacy key (AES, optional)"
                type="password"
                autoComplete="off"
                value={privKey}
                onChange={(event) => setPrivKey(event.target.value)}
              />
            </>
          )}
          <div className="sm:col-span-2">
            <Button
              onClick={() => void save()}
              disabled={busy || (version === '2c' ? !community : !username)}
            >
              Save credentials
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
