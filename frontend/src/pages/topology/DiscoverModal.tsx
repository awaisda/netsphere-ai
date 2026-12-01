import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { Button, Input, Modal } from '../../components/ui';
import { api } from '../../api/client';
import { toast } from '../../stores/toast';

/** Sweep a private subnet over SNMP v2c and add the devices that answer. */
export function DiscoverModal({ isOpen, onClose }: { isOpen: boolean; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [cidr, setCidr] = useState('192.168.88.0/24');
  const [community, setCommunity] = useState('');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Awaited<ReturnType<typeof api.discoverDevices>> | null>(null);

  const run = async () => {
    setBusy(true);
    setResult(null);
    try {
      const outcome = await api.discoverDevices(cidr, community);
      setResult(outcome);
      setCommunity('');
      void queryClient.invalidateQueries({ queryKey: ['topology'] });
      toast.success('Discovery finished', `${outcome.created.length} new devices added.`);
    } catch (error) {
      toast.error('Discovery failed', error instanceof Error ? error.message : undefined);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal isOpen={isOpen} onClose={onClose} title="Discover devices" size="lg">
      <div className="space-y-4">
        <p className="text-sm text-dark-700">
          Scans a private range (up to a /22) over SNMP v2c. Devices already in the topology are skipped; new ones are
          added with these credentials so polling can start immediately.
        </p>
        <div className="grid gap-3 sm:grid-cols-2">
          <Input label="Subnet (CIDR)" value={cidr} onChange={(event) => setCidr(event.target.value)} />
          <Input
            label="SNMP community"
            type="password"
            autoComplete="off"
            value={community}
            onChange={(event) => setCommunity(event.target.value)}
          />
        </div>
        <Button onClick={() => void run()} disabled={busy || !cidr || !community}>
          {busy ? 'Scanning…' : 'Start discovery'}
        </Button>
        {result && (
          <div className="rounded-lg border border-dark-200 p-3 text-sm">
            <p>
              Scanned {result.scanned} addresses, {result.responded} answered, {result.already_known.length} already known.
            </p>
            <ul className="mt-2 list-disc pl-5">
              {result.created.map((device) => (
                <li key={device.ip}>
                  {device.name} ({device.ip}) — {device.vendor ?? 'unknown vendor'}, {device.node_type}
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </Modal>
  );
}
