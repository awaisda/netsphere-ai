import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Input } from '../../components/ui';
import { api } from '../../api/client';
import { toast } from '../../stores/toast';

/** Config backup: SSH login (write-only), back up now, history and diff of the last two snapshots. */
export function ConfigPanel({ nodeId }: { nodeId: string }) {
  const queryClient = useQueryClient();
  const { data: snapshots } = useQuery({
    queryKey: ['node-configs', nodeId],
    queryFn: () => api.getNodeConfigs(nodeId),
    retry: false,
  });
  const [editing, setEditing] = useState(false);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [diff, setDiff] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const run = async (action: () => Promise<void>, failure: string) => {
    setBusy(true);
    try {
      await action();
    } catch (error) {
      toast.error(failure, error instanceof Error ? error.message : undefined);
    } finally {
      setBusy(false);
    }
  };

  const save = () =>
    run(async () => {
      await api.setNodeSsh(nodeId, { username, password });
      setPassword('');
      setEditing(false);
      toast.success('SSH login saved', 'Stored encrypted; never shown again.');
    }, 'Could not save SSH login');

  const backup = () =>
    run(async () => {
      const outcome = await api.backupNode(nodeId);
      toast.success(outcome.changed ? 'Config changed' : outcome.first ? 'First backup stored' : 'No change');
      await queryClient.invalidateQueries({ queryKey: ['node-configs', nodeId] });
    }, 'Backup failed');

  const showDiff = () =>
    run(async () => {
      const result = await api.diffNodeConfigs(nodeId);
      setDiff(result.identical ? 'No differences.' : result.diff);
    }, 'Could not build diff');

  const list = snapshots?.snapshots ?? [];
  return (
    <div className="rounded-lg border border-dark-200 p-4">
      <div className="flex items-center justify-between">
        <h4 className="font-medium text-dark-900">Config backup ({list.length} snapshots)</h4>
        <div className="flex gap-2">
          <Button variant="secondary" size="sm" onClick={() => setEditing((value) => !value)}>
            SSH login
          </Button>
          <Button size="sm" onClick={() => void backup()} disabled={busy}>
            Back up now
          </Button>
          <Button variant="secondary" size="sm" onClick={() => void showDiff()} disabled={busy || list.length < 2}>
            Diff last two
          </Button>
        </div>
      </div>
      {editing && (
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <Input label="Username" value={username} onChange={(event) => setUsername(event.target.value)} />
          <Input
            label="Password"
            type="password"
            autoComplete="off"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
          <div className="sm:col-span-2">
            <Button onClick={() => void save()} disabled={busy || !username || !password}>
              Save SSH login
            </Button>
          </div>
        </div>
      )}
      {list[0] && (
        <p className="mt-2 text-xs text-dark-600">Latest snapshot: {new Date(list[0].taken_at).toLocaleString()}</p>
      )}
      {diff !== null && (
        <pre className="mt-3 max-h-64 overflow-auto rounded bg-dark-900 p-3 text-xs text-green-200">{diff}</pre>
      )}
    </div>
  );
}
