import { useState } from 'react';
import { Button, Card, Select } from '../../components/ui';
import { api } from '../../api/client';
import { toast } from '../../stores/toast';

/** Printable service report (availability, alerts, changes) to hand to a customer. */
export function ReportPanel() {
  const [days, setDays] = useState('7');
  const [busy, setBusy] = useState(false);

  const open = async () => {
    setBusy(true);
    try {
      const html = await api.getReportHtml(Number(days));
      const url = URL.createObjectURL(new Blob([html], { type: 'text/html' }));
      window.open(url, '_blank', 'noopener');
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (error) {
      toast.error('Could not build the report', error instanceof Error ? error.message : undefined);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card>
      <p className="mb-4 text-sm text-dark-700">
        A one-page summary of availability, busiest and least available devices, alert statistics and configuration
        changes. Opens in a new tab: use the browser&apos;s Print / Save as PDF to send it to the customer.
      </p>
      <div className="flex items-end gap-3">
        <div className="w-48">
          <Select
            label="Period"
            value={days}
            onChange={(event) => setDays(event.target.value)}
            options={[
              { value: '7', label: 'Last 7 days' },
              { value: '30', label: 'Last 30 days' },
              { value: '90', label: 'Last 90 days' },
            ]}
          />
        </div>
        <Button onClick={() => void open()} disabled={busy}>
          {busy ? 'Building…' : 'Open report'}
        </Button>
      </div>
    </Card>
  );
}
