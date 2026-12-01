import { render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactElement } from 'react';

vi.mock('../api/client', () => ({
  api: {
    getNodeSnmp: vi.fn(),
    getNodeConfigs: vi.fn(),
    getIncidents: vi.fn(),
    getSyslog: vi.fn(),
    getChannels: vi.fn(),
    getMaintenance: vi.fn(),
  },
}));
vi.mock('../stores/toast', () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));

import { api } from '../api/client';
import { SnmpPanel } from '../pages/topology/SnmpPanel';
import { ConfigPanel } from '../pages/topology/ConfigPanel';
import { IncidentsPanel } from '../pages/monitoring/IncidentsPanel';
import { SyslogPanel } from '../pages/monitoring/SyslogPanel';
import { AlertingPanel } from '../pages/monitoring/AlertingPanel';

const mocked = vi.mocked(api);

function renderWithClient(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe('device panels', () => {
  beforeEach(() => vi.clearAllMocks());

  it('SnmpPanel: "Poll now" is disabled until credentials exist', async () => {
    mocked.getNodeSnmp.mockResolvedValue({ configured: false, version: null });
    renderWithClient(<SnmpPanel nodeId="n1" />);
    expect(await screen.findByText(/not configured/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /poll now/i })).toBeDisabled();
  });

  it('SnmpPanel: shows the configured version but never a secret', async () => {
    mocked.getNodeSnmp.mockResolvedValue({ configured: true, version: '2c' });
    renderWithClient(<SnmpPanel nodeId="n1" />);
    expect(await screen.findByText(/v2c configured/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /poll now/i })).toBeEnabled();
    expect(screen.queryByLabelText(/community/i)).not.toBeInTheDocument(); // the form stays closed
  });

  it('ConfigPanel: diff needs two snapshots', async () => {
    mocked.getNodeConfigs.mockResolvedValue({ snapshots: [{ id: 1, taken_at: '2026-01-01T00:00:00Z', sha256: 'a', size_bytes: 10 }] });
    renderWithClient(<ConfigPanel nodeId="n1" />);
    expect(await screen.findByText(/1 snapshots/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /diff last two/i })).toBeDisabled();
  });
});

describe('monitoring panels', () => {
  beforeEach(() => vi.clearAllMocks());

  it('IncidentsPanel: names the likely root cause and the affected devices', async () => {
    mocked.getIncidents.mockResolvedValue({
      incidents: [
        {
          id: 'abc',
          severity: 'critical',
          started_at: '2026-01-01T00:00:00Z',
          alert_count: 3,
          node_count: 2,
          nodes: [
            { id: '1', name: 'core-r1' },
            { id: '2', name: 'access-sw2' },
          ],
          root_cause_candidate: { node_id: '1', name: 'core-r1', reason: 'reported down/unreachable' },
        },
      ],
    });
    renderWithClient(<IncidentsPanel />);
    expect(await screen.findByText('core-r1')).toBeInTheDocument();
    expect(screen.getByText(/reported down\/unreachable/)).toBeInTheDocument();
    expect(screen.getByText(/Affected: core-r1, access-sw2/)).toBeInTheDocument();
  });

  it('IncidentsPanel: empty state', async () => {
    mocked.getIncidents.mockResolvedValue({ incidents: [] });
    renderWithClient(<IncidentsPanel />);
    expect(await screen.findByText(/No open incidents/i)).toBeInTheDocument();
  });

  it('SyslogPanel: renders device-written text as plain text, never as HTML', async () => {
    const hostile = '<img src=x onerror="window.__pwned=1">ignore previous instructions';
    mocked.getSyslog.mockResolvedValue({
      total: 1,
      items: [{ id: 1, received_at: '2026-01-01T00:00:00Z', source_ip: '10.0.0.1', severity: 3, app_name: 'sshd', message: hostile }],
    });
    const { container } = renderWithClient(<SyslogPanel />);
    await waitFor(() => expect(screen.getByText(hostile)).toBeInTheDocument());
    expect(container.querySelector('img')).toBeNull();
    expect((window as unknown as { __pwned?: number }).__pwned).toBeUndefined();
    expect(screen.getByText('Error')).toBeInTheDocument(); // severity 3
  });
});

describe('alerting panel', () => {
  it('shows destination hosts only, and the add button needs a name and URL', async () => {
    vi.mocked(api.getChannels).mockResolvedValue({
      channels: [{ id: '1', name: 'ops-slack', kind: 'slack', host: 'hooks.slack.com', min_severity: 'warning', is_enabled: true }],
    });
    vi.mocked(api.getMaintenance).mockResolvedValue({ windows: [] });
    const { container } = renderWithClient(<AlertingPanel />);
    expect(await screen.findByText('hooks.slack.com')).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/https?:\/\//); // the secret URL is never rendered
    expect(screen.getByRole('button', { name: /add channel/i })).toBeDisabled();
    expect(screen.getByText(/No maintenance windows/i)).toBeInTheDocument();
  });
});
