import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Card, Input, Select, Table } from '../../components/ui';
import { api } from '../../api/client';
import { toast } from '../../stores/toast';

/** MSP staff: create customer tenants and the users who may see only that customer's devices. */
export function CustomersTab() {
  const queryClient = useQueryClient();
  const { data } = useQuery({ queryKey: ['tenants'], queryFn: () => api.getTenants() });
  const [name, setName] = useState('');
  const [tenantId, setTenantId] = useState('');
  const [email, setEmail] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const tenants = data?.tenants ?? [];

  const attempt = async (action: () => Promise<void>, failure: string) => {
    try {
      await action();
    } catch (error) {
      toast.error(failure, error instanceof Error ? error.message : undefined);
    }
  };

  const addTenant = () =>
    attempt(async () => {
      await api.createTenant(name);
      setName('');
      toast.success('Customer created');
      await queryClient.invalidateQueries({ queryKey: ['tenants'] });
    }, 'Could not create customer');

  const addUser = () =>
    attempt(async () => {
      const created = await api.createCustomerUser({ email, username, password, tenant_id: tenantId || tenants[0]?.id });
      await api.assignRoleByName(created.id, 'tenant_admin');
      setEmail('');
      setUsername('');
      setPassword('');
      toast.success('Customer user created', 'They can only see their own devices, metrics, alerts and configs.');
    }, 'Could not create user');

  return (
    <div className="space-y-6">
      <Card>
        <h3 className="mb-3 font-medium text-dark-900">Customers</h3>
        <Table
          columns={[{ key: 'name', header: 'Customer' }, { key: 'id', header: 'Id' }]}
          data={tenants}
          keyField="id"
          emptyMessage="No customers yet. Devices created by platform staff belong to no customer."
        />
        <div className="mt-4 flex items-end gap-3">
          <div className="w-64">
            <Input label="New customer name" value={name} onChange={(event) => setName(event.target.value)} />
          </div>
          <Button onClick={() => void addTenant()} disabled={!name}>
            Add customer
          </Button>
        </div>
      </Card>

      {tenants.length > 0 && (
        <Card>
          <h3 className="mb-1 font-medium text-dark-900">Customer login</h3>
          <p className="mb-3 text-sm text-dark-700">
            Customer users see only their own devices. IPAM, security, cloud and automation stay hidden from them.
          </p>
          <div className="grid gap-3 sm:grid-cols-2">
            <Select
              label="Customer"
              value={tenantId || tenants[0].id}
              onChange={(event) => setTenantId(event.target.value)}
              options={tenants.map((tenant) => ({ value: tenant.id, label: tenant.name }))}
            />
            <Input label="Email" type="email" value={email} onChange={(event) => setEmail(event.target.value)} />
            <Input label="Username" value={username} onChange={(event) => setUsername(event.target.value)} />
            <Input
              label="Password (12+ chars, upper/lower/digit/symbol)"
              type="password"
              autoComplete="new-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </div>
          <div className="mt-3">
            <Button onClick={() => void addUser()} disabled={!email || !username || password.length < 12}>
              Create customer user
            </Button>
          </div>
        </Card>
      )}
    </div>
  );
}
