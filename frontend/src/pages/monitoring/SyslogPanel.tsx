import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Badge, Card, Input, LoadingSpinner, Select, Table } from '../../components/ui';
import { api } from '../../api/client';

const SEVERITIES = ['Emergency', 'Alert', 'Critical', 'Error', 'Warning', 'Notice', 'Info', 'Debug'];

/** Received syslog messages. Message text comes from devices: it is rendered as plain text only. */
export function SyslogPanel() {
  const [search, setSearch] = useState('');
  const [maxSeverity, setMaxSeverity] = useState('');
  const { data, isLoading } = useQuery({
    queryKey: ['syslog', search, maxSeverity],
    queryFn: () => api.getSyslog({ q: search || undefined, max_severity: maxSeverity === '' ? undefined : Number(maxSeverity) }),
    refetchInterval: 15000,
  });

  return (
    <Card>
      <div className="mb-4 grid gap-3 sm:grid-cols-3">
        <Input label="Search message" value={search} onChange={(event) => setSearch(event.target.value)} />
        <Select
          label="Severity"
          value={maxSeverity}
          onChange={(event) => setMaxSeverity(event.target.value)}
          options={[
            { value: '', label: 'All' },
            { value: '3', label: 'Error and worse' },
            { value: '4', label: 'Warning and worse' },
          ]}
        />
      </div>
      {isLoading ? (
        <LoadingSpinner />
      ) : (
        <Table
          columns={[
            { key: 'received_at', header: 'Time', render: (row) => new Date(row.received_at).toLocaleString() },
            { key: 'source_ip', header: 'Source' },
            {
              key: 'severity',
              header: 'Severity',
              render: (row) => (
                <Badge variant={row.severity <= 3 ? 'danger' : row.severity === 4 ? 'warning' : 'info'}>
                  {SEVERITIES[row.severity]}
                </Badge>
              ),
            },
            { key: 'app_name', header: 'App', render: (row) => row.app_name || '-' },
            { key: 'message', header: 'Message', render: (row) => <span className="break-all font-mono text-xs">{row.message}</span> },
          ]}
          data={data?.items ?? []}
          keyField="id"
          emptyMessage="No syslog messages yet. Point devices at UDP port 5514 and set SYSLOG_ENABLED=true."
        />
      )}
    </Card>
  );
}
