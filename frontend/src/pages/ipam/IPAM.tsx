import { Card, Button, Badge, Table, Pagination, Input, Tabs, LoadingSpinner } from '../../components/ui';
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '../../api/client';

export default function IPAM() {
  const [activeTab, setActiveTab] = useState('networks');
  const [page, setPage] = useState(1);
  const [pageSize] = useState(20);

  const { data: networks, isLoading: networksLoading } = useQuery({
    queryKey: ['ipam', 'networks', page],
    queryFn: () => api.getNetworks({ page, page_size: pageSize }),
  });

  const { data: subnets } = useQuery({
    queryKey: ['ipam', 'subnets'],
    queryFn: () => api.getSubnets(),
  });

  if (activeTab === 'networks' && networksLoading) {
    return <LoadingSpinner size="lg" />;
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-dark-900">IP Address Management</h1>
          <p className="text-dark-600">Manage networks, subnets, and IP allocations</p>
        </div>
        <Button onClick={() => {}}>Add Network</Button>
      </div>

      <Tabs
        tabs={[
          { id: 'networks', label: 'Networks' },
          { id: 'subnets', label: 'Subnets' },
          { id: 'calculator', label: 'CIDR Calculator' },
        ]}
        activeTab={activeTab}
        onChange={setActiveTab}
      />

      {activeTab === 'networks' && (
        <Card>
          <Table
            columns={[
              { key: 'name', header: 'Name', render: (row) => <span className="font-medium">{row.name}</span> },
              { key: 'cidr', header: 'CIDR', render: (row) => <code className="px-2 py-1 bg-dark-100 rounded text-sm">{row.cidr}</code> },
              { key: 'version', header: 'Version', render: (row) => <Badge variant="info">IPv{row.version}</Badge> },
              { key: 'vlan_id', header: 'VLAN' },
              { key: 'vrf_name', header: 'VRF' },
              { key: 'actions', header: 'Actions', render: () => (
                <div className="flex items-center gap-2">
                  <Button variant="ghost" size="sm">View</Button>
                  <Button variant="ghost" size="sm">Subnets</Button>
                </div>
              )},
            ]}
            data={networks?.items || []}
            keyField="id"
            emptyMessage="No networks defined"
          />
          {networks && networks.pages > 1 && <Pagination currentPage={page} totalPages={networks.pages} onPageChange={setPage} />}
        </Card>
      )}

      {activeTab === 'subnets' && (
        <Card>
          <Table
            columns={[
              { key: 'name', header: 'Name', render: (row) => <span className="font-medium">{row.name}</span> },
              { key: 'cidr', header: 'CIDR', render: (row) => <code className="px-2 py-1 bg-dark-100 rounded text-sm">{row.cidr}</code> },
              { key: 'network_id', header: 'Network' },
              { key: 'gateway_ip', header: 'Gateway' },
              { key: 'purpose', header: 'Purpose', render: (row) => row.purpose ? <Badge variant="info">{row.purpose}</Badge> : null },
              { key: 'actions', header: 'Actions', render: () => (
                <div className="flex items-center gap-2">
                  <Button variant="ghost" size="sm">View IPs</Button>
                  <Button variant="ghost" size="sm">Utilization</Button>
                </div>
              )},
            ]}
            data={subnets?.subnets || []}
            keyField="id"
            emptyMessage="No subnets defined"
          />
        </Card>
      )}

      {activeTab === 'calculator' && (
        <Card className="max-w-2xl">
          <h2 className="text-lg font-semibold mb-4">CIDR Calculator</h2>
          <div className="space-y-4">
            <Input label="CIDR" placeholder="10.0.0.0/8" />
            <div className="grid gap-4 sm:grid-cols-2">
              <Input label="Subnet Count (optional)" type="number" placeholder="4" />
              <Input label="Hosts per Subnet (optional)" type="number" placeholder="256" />
            </div>
            <Button>Calculate</Button>
            <div className="bg-dark-50 p-4 rounded-lg text-sm">
              <p className="text-dark-500">Enter a CIDR to see network details, broadcast address, usable hosts, and subnet breakdown.</p>
            </div>
          </div>
        </Card>
      )}
    </div>
  );
}