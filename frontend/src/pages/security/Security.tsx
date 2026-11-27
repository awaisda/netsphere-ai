import { Card, Button, Badge, Table, Pagination, Tabs } from '../../components/ui';
import { Shield, AlertTriangle } from 'lucide-react';
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '../../api/client';

export default function Security() {
  const [activeTab, setActiveTab] = useState('events');
  const [page, setPage] = useState(1);
  const [pageSize] = useState(20);

  const { data: events } = useQuery({
    queryKey: ['security', 'events', page],
    queryFn: () => api.getSecurityEvents({ page, page_size: pageSize }),
  });

  const { data: alerts } = useQuery({
    queryKey: ['security', 'alerts', page],
    queryFn: () => api.getSecurityAlerts({ page, page_size: pageSize }),
  });

  const { data: rules } = useQuery({
    queryKey: ['security', 'rules'],
    queryFn: () => api.getDetectionRules(),
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-dark-900">Security Center</h1>
          <p className="text-dark-600">Threat detection, alert management, and security monitoring</p>
        </div>
        <div className="flex gap-2">
          <Button variant="secondary">Create Detection Rule</Button>
          <Button><Shield className="w-4 h-4" /> Security</Button>
        </div>
      </div>

      <Tabs
        tabs={[
          { id: 'events', label: 'Security Events', icon: <Shield className="w-4 h-4" /> },
          { id: 'alerts', label: 'Security Alerts', icon: <AlertTriangle className="w-4 h-4" /> },
          { id: 'rules', label: 'Detection Rules', icon: <Shield className="w-4 h-4" /> },
        ]}
        activeTab={activeTab}
        onChange={setActiveTab}
      />

      {activeTab === 'events' && (
        <Card>
          <Table
            columns={[
              { key: 'event_type', header: 'Event Type', render: (row) => <span className="font-medium">{row.event_type}</span> },
              { key: 'source_ip', header: 'Source IP' },
              { key: 'destination_ip', header: 'Dest IP' },
              { key: 'protocol', header: 'Protocol' },
              { key: 'severity', header: 'Severity', render: (row) => <Badge variant={row.severity === 'critical' ? 'danger' : row.severity === 'high' ? 'warning' : row.severity === 'medium' ? 'warning' : 'info'}> {row.severity} </Badge> },
              { key: 'confidence', header: 'Confidence', render: (row) => `${row.confidence}%` },
              { key: 'detection_method', header: 'Method' },
              { key: 'detected_at', header: 'Detected', render: (row) => new Date(row.detected_at).toLocaleString() },
            ]}
            data={events?.items || []}
            keyField="id"
            emptyMessage="No security events"
          />
          {events && events.pages > 1 && <Pagination currentPage={page} totalPages={events.pages} onPageChange={setPage} />}
        </Card>
      )}

      {activeTab === 'alerts' && (
        <Card>
          <Table
            columns={[
              { key: 'title', header: 'Title', render: (row) => <span className="font-medium">{row.title}</span> },
              { key: 'severity', header: 'Severity', render: (row) => <Badge variant={row.severity === 'critical' ? 'danger' : row.severity === 'high' ? 'warning' : row.severity === 'medium' ? 'warning' : 'info'}> {row.severity} </Badge> },
              { key: 'status', header: 'Status', render: (row) => <Badge variant={row.status === 'open' ? 'danger' : row.status === 'investigating' ? 'warning' : row.status === 'acknowledged' ? 'info' : 'success'}> {row.status} </Badge> },
              { key: 'affected_nodes', header: 'Affected Nodes', render: (row) => `${row.affected_nodes?.length || 0}` },
              { key: 'mitre_techniques', header: 'MITRE', render: (row) => row.mitre_techniques?.join(', ') || '-' },
              { key: 'created_at', header: 'Created', render: (row) => new Date(row.created_at).toLocaleString() },
              { key: 'actions', header: 'Actions', render: () => (
                <div className="flex items-center gap-2">
                  <Button variant="ghost" size="sm">View</Button>
                  <Button variant="ghost" size="sm">Update</Button>
                </div>
              )},
            ]}
            data={alerts?.items || []}
            keyField="id"
            emptyMessage="No security alerts"
          />
          {alerts && alerts.pages > 1 && <Pagination currentPage={page} totalPages={alerts.pages} onPageChange={setPage} />}
        </Card>
      )}

      {activeTab === 'rules' && (
        <Card>
          <Table
            columns={[
              { key: 'name', header: 'Name', render: (row) => <span className="font-medium">{row.name}</span> },
              { key: 'rule_type', header: 'Type', render: (row) => <Badge variant="info">{row.rule_type}</Badge> },
              { key: 'severity', header: 'Severity', render: (row) => <Badge variant={row.severity === 'critical' ? 'danger' : row.severity === 'high' ? 'warning' : row.severity === 'medium' ? 'warning' : 'info'}> {row.severity} </Badge> },
              { key: 'mitre_technique', header: 'MITRE Technique' },
              { key: 'is_enabled', header: 'Enabled', render: (row) => <Badge variant={row.is_enabled ? 'success' : 'gray'}> {row.is_enabled ? 'Yes' : 'No'} </Badge> },
              { key: 'actions', header: 'Actions', render: () => (
                <div className="flex items-center gap-2">
                  <Button variant="ghost" size="sm">Edit</Button>
                  <Button variant="ghost" size="sm" className="text-red-600">Delete</Button>
                </div>
              )},
            ]}
            data={rules || []}
            keyField="id"
            emptyMessage="No detection rules"
          />
        </Card>
      )}
    </div>
  );
}