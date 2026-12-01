import { CustomersTab } from './CustomersTab';
import { Card, Button, Input, Select, Tabs, Badge, Alert, Modal, LoadingSpinner } from '../../components/ui';
import { User, Shield, Key, Plus, Key as KeyIcon, Copy, Monitor } from 'lucide-react';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { api } from '../../api/client';
import { describeError, useAuth, useAuthStore } from '../../stores/auth';
import { toast } from '../../stores/toast';
import type { MFAEnableResponse, UUID } from '../../types/api';

// API-key scopes are resource:action; MCP/AI clients should use the narrowest preset that works.
const SCOPE_PRESETS: Record<string, { label: string; scopes: string[] }> = {
  read: { label: 'Read only (recommended for MCP clients)', scopes: ['*:read'] },
  ai: { label: 'Read + AI chat', scopes: ['*:read', 'ai:write'] },
  full: { label: 'Full access (read + write)', scopes: ['*:*'] },
};

const copy = async (text: string) => {
  try {
    await navigator.clipboard.writeText(text);
    toast.success('Copied to clipboard');
  } catch {
    toast.error('Copy failed', 'Select the text and copy it manually.');
  }
};

export default function Settings() {
  const { user } = useAuth();
  const [activeTab, setActiveTab] = useState('profile');

  const tabs = [
    { id: 'profile', label: 'Profile', icon: <User className="w-4 h-4" />, render: () => <ProfileTab /> },
    { id: 'security', label: 'Security', icon: <Shield className="w-4 h-4" />, render: () => <SecurityTab /> },
    { id: 'api-keys', label: 'API Keys', icon: <Key className="w-4 h-4" />, render: () => <ApiKeysTab /> },
    ...(user?.is_superuser && !user?.tenant_id
      ? [{ id: 'customers', label: 'Customers', icon: <User className="w-4 h-4" />, render: () => <CustomersTab /> }]
      : []),
  ];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-dark-900">Settings</h1>
        <p className="text-dark-600">Manage your account and security settings</p>
      </div>
      <Tabs tabs={tabs.map((t) => ({ id: t.id, label: t.label, icon: t.icon }))} activeTab={activeTab} onChange={setActiveTab} />
      {tabs.find((t) => t.id === activeTab)?.render()}
    </div>
  );
}

function ProfileTab() {
  const { user } = useAuth();
  const [fullName, setFullName] = useState(user?.full_name || '');
  const [email, setEmail] = useState(user?.email || '');

  const save = useMutation({
    mutationFn: () => api.updateMe({ full_name: fullName.trim(), email: email.trim() }),
    onSuccess: (updated) => {
      useAuthStore.setState({ user: updated });
      toast.success('Profile updated');
    },
    onError: (error) => toast.error('Could not update profile', describeError(error, 'Request failed')),
  });

  return (
    <Card>
      <h2 className="text-lg font-semibold mb-4">Profile Information</h2>
      <form
        className="space-y-4 max-w-md"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <Input label="Full Name" value={fullName} onChange={(e) => setFullName(e.target.value)} />
        <Input label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        <Input label="Username" value={user?.username ?? ''} disabled helperText="Username cannot be changed" />
        <div className="flex items-center gap-2">
          <Badge variant="info">{user?.is_superuser ? 'Super Admin' : 'Standard User'}</Badge>
          {user?.mfa_enabled && <Badge variant="success">MFA Enabled</Badge>}
        </div>
        <Button type="submit" loading={save.isPending}>Save Changes</Button>
      </form>
    </Card>
  );
}

function SecurityTab() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { user, logout } = useAuth();
  const [password, setPassword] = useState({ current: '', next: '', confirm: '' });
  const [enrollment, setEnrollment] = useState<MFAEnableResponse | null>(null);

  const changePassword = useMutation({
    mutationFn: () => api.changePassword(password.current, password.next),
    onSuccess: async () => {
      toast.success('Password changed', 'Please sign in again with the new password.');
      await logout();
      navigate('/login');
    },
    onError: (error) => toast.error('Password not changed', describeError(error, 'Request failed')),
  });

  const startMfa = useMutation({
    mutationFn: () => api.enableMFA(),
    onSuccess: setEnrollment,
    onError: (error) => toast.error('Could not start MFA setup', describeError(error, 'Request failed')),
  });

  const disableMfa = useMutation({
    mutationFn: (code: string) => api.disableMFA(code),
    onSuccess: async () => {
      toast.success('MFA disabled');
      await useAuthStore.getState().fetchMe();
    },
    onError: (error) => toast.error('MFA not disabled', describeError(error, 'Request failed')),
  });

  const { data: sessions, isLoading: sessionsLoading } = useQuery({
    queryKey: ['auth', 'sessions'],
    queryFn: () => api.getSessions(),
  });
  const revoke = useMutation({
    mutationFn: (id: UUID) => api.revokeSession(id),
    onSuccess: () => {
      toast.success('Session revoked');
      queryClient.invalidateQueries({ queryKey: ['auth', 'sessions'] });
    },
    onError: (error) => toast.error('Revoke failed', describeError(error, 'Request failed')),
  });

  const mismatch = password.confirm.length > 0 && password.next !== password.confirm;

  return (
    <div className="space-y-6">
      <Card>
        <h2 className="text-lg font-semibold mb-4">Password</h2>
        <form
          className="space-y-4 max-w-md"
          onSubmit={(e) => {
            e.preventDefault();
            if (!mismatch) changePassword.mutate();
          }}
        >
          <Input label="Current Password" type="password" autoComplete="current-password" value={password.current} onChange={(e) => setPassword({ ...password, current: e.target.value })} required />
          <Input
            label="New Password"
            type="password"
            autoComplete="new-password"
            value={password.next}
            onChange={(e) => setPassword({ ...password, next: e.target.value })}
            required
            helperText="At least 12 characters with upper/lower case, a number and a symbol"
          />
          <Input
            label="Confirm New Password"
            type="password"
            autoComplete="new-password"
            value={password.confirm}
            onChange={(e) => setPassword({ ...password, confirm: e.target.value })}
            required
            error={mismatch ? 'Passwords do not match' : undefined}
          />
          <Button type="submit" loading={changePassword.isPending} disabled={mismatch}>Change Password</Button>
          <p className="text-xs text-dark-500">Changing your password signs out all of your sessions.</p>
        </form>
      </Card>

      <Card>
        <div className="flex items-center justify-between mb-4">
          <div>
            <h3 className="font-semibold">Multi-Factor Authentication</h3>
            <p className="text-sm text-dark-500">Require a TOTP code from an authenticator app at sign-in</p>
          </div>
          <Badge variant={user?.mfa_enabled ? 'success' : 'gray'}>{user?.mfa_enabled ? 'Enabled' : 'Disabled'}</Badge>
        </div>
        {user?.mfa_enabled ? (
          <Button
            variant="danger"
            loading={disableMfa.isPending}
            onClick={() => {
              const code = window.prompt('Enter a current authenticator code (or a backup code) to disable MFA');
              if (code) disableMfa.mutate(code.trim());
            }}
          >
            Disable MFA
          </Button>
        ) : (
          <Button onClick={() => startMfa.mutate()} loading={startMfa.isPending}>
            <Shield className="w-4 h-4 mr-2" /> Set up MFA
          </Button>
        )}
      </Card>

      <Card>
        <h3 className="font-semibold mb-4">Active Sessions</h3>
        {sessionsLoading ? (
          <LoadingSpinner />
        ) : (
          <div className="space-y-2">
            {(sessions ?? []).map((session) => (
              <div key={session.id} className="flex items-center justify-between gap-3 p-3 bg-dark-50 rounded-lg border border-dark-200">
                <div className="flex items-start gap-3 min-w-0">
                  <Monitor className="w-5 h-5 text-dark-400 mt-0.5 flex-shrink-0" />
                  <div className="min-w-0">
                    <p className="text-sm font-medium truncate">{session.user_agent || 'Unknown client'}</p>
                    <p className="text-xs text-dark-500">
                      {session.ip_address || 'unknown IP'} · signed in {new Date(session.created_at).toLocaleString()} · expires{' '}
                      {new Date(session.expires_at).toLocaleDateString()}
                    </p>
                  </div>
                </div>
                <Button variant="ghost" size="sm" className="text-red-600" onClick={() => revoke.mutate(session.id)}>
                  Revoke
                </Button>
              </div>
            ))}
            {sessions?.length === 0 && <p className="text-sm text-dark-500">No active sessions.</p>}
          </div>
        )}
      </Card>

      {enrollment && <MfaEnrollModal enrollment={enrollment} onClose={() => setEnrollment(null)} />}
    </div>
  );
}

function MfaEnrollModal({ enrollment, onClose }: { enrollment: MFAEnableResponse; onClose: () => void }) {
  const [code, setCode] = useState('');
  const verify = useMutation({
    mutationFn: () => api.verifyMFA(code.trim()),
    onSuccess: async () => {
      toast.success('MFA enabled', 'You will be asked for a code at your next sign-in.');
      await useAuthStore.getState().fetchMe();
      onClose();
    },
    onError: (error) => toast.error('Code not accepted', describeError(error, 'Check the code and try again')),
  });

  return (
    <Modal isOpen onClose={onClose} title="Set up MFA" size="lg">
      <div className="space-y-4">
        <ol className="list-decimal list-inside text-sm space-y-1 text-dark-700">
          <li>Scan the QR code with an authenticator app (or enter the secret manually).</li>
          <li>Save the backup codes somewhere safe. Each works once if you lose your device.</li>
          <li>Enter the 6-digit code from the app to finish.</li>
        </ol>
        <div className="flex flex-col sm:flex-row gap-4 items-start">
          {enrollment.qr_code_image && <img src={enrollment.qr_code_image} alt="MFA QR code" className="w-40 h-40 border border-dark-200 rounded" />}
          <div className="space-y-2 text-sm min-w-0">
            <p className="font-medium">Secret</p>
            <div className="flex items-center gap-2">
              <code className="bg-dark-50 px-2 py-1 rounded break-all">{enrollment.secret}</code>
              <Button variant="ghost" size="sm" aria-label="Copy secret" onClick={() => copy(enrollment.secret)}>
                <Copy className="w-4 h-4" />
              </Button>
            </div>
          </div>
        </div>
        <div>
          <div className="flex items-center justify-between">
            <p className="text-sm font-medium">Backup codes</p>
            <Button variant="ghost" size="sm" onClick={() => copy(enrollment.backup_codes.join('\n'))}>
              <Copy className="w-4 h-4" /> Copy all
            </Button>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-2 mt-2">
            {enrollment.backup_codes.map((backup) => (
              <code key={backup} className="bg-dark-50 px-2 py-1 rounded text-center text-sm">{backup}</code>
            ))}
          </div>
        </div>
        <form
          className="flex gap-2 items-end"
          onSubmit={(e) => {
            e.preventDefault();
            if (/^\d{6}$/.test(code.trim())) verify.mutate();
          }}
        >
          <Input label="Authenticator code" value={code} onChange={(e) => setCode(e.target.value)} placeholder="123456" inputMode="numeric" maxLength={6} autoComplete="one-time-code" />
          <Button type="submit" loading={verify.isPending} disabled={!/^\d{6}$/.test(code.trim())}>Verify &amp; enable</Button>
        </form>
      </div>
    </Modal>
  );
}

function ApiKeysTab() {
  const queryClient = useQueryClient();
  const [showCreate, setShowCreate] = useState(false);
  const [name, setName] = useState('');
  const [expiresInDays, setExpiresInDays] = useState('90');
  const [scopePreset, setScopePreset] = useState('read');
  const [createdKey, setCreatedKey] = useState<string | null>(null);

  const { data: apiKeys, isLoading } = useQuery({ queryKey: ['api-keys'], queryFn: () => api.getApiKeys() });
  const invalidate = () => queryClient.invalidateQueries({ queryKey: ['api-keys'] });

  const create = useMutation({
    mutationFn: () => {
      const days = Number(expiresInDays);
      const expires_at = days > 0 ? new Date(Date.now() + days * 86_400_000).toISOString() : undefined;
      return api.createApiKey({ name: name.trim(), scopes: SCOPE_PRESETS[scopePreset].scopes, expires_at });
    },
    onSuccess: (created) => {
      setCreatedKey(created.key);
      setShowCreate(false);
      setName('');
      invalidate();
    },
    onError: (error) => toast.error('Could not create key', describeError(error, 'Request failed')),
  });

  const revoke = useMutation({
    mutationFn: (id: UUID) => api.revokeApiKey(id),
    onSuccess: () => {
      toast.success('API key revoked');
      invalidate();
    },
    onError: (error) => toast.error('Revoke failed', describeError(error, 'Request failed')),
  });

  return (
    <div className="space-y-6">
      <Card>
        <div className="flex items-center justify-between mb-4">
          <div>
            <h2 className="text-lg font-semibold">API Keys</h2>
            <p className="text-sm text-dark-500">Send as the <code>X-API-Key</code> header. Keys act with your permissions.</p>
          </div>
          <Button onClick={() => setShowCreate(true)}><Plus className="w-4 h-4 mr-2" /> Create API Key</Button>
        </div>
        {isLoading ? (
          <LoadingSpinner />
        ) : !apiKeys?.length ? (
          <div className="text-center py-8 text-dark-500">
            <KeyIcon className="w-12 h-12 mx-auto mb-4 text-dark-300" />
            <p>No API keys yet</p>
          </div>
        ) : (
          <div className="space-y-3">
            {apiKeys.map((key) => (
              <div key={key.id} className="flex items-center justify-between p-3 bg-dark-50 rounded-lg border border-dark-200">
                <div>
                  <p className="font-medium">{key.name}</p>
                  <p className="text-sm text-dark-500 font-mono">{key.key_prefix}••••••••</p>
                  <p className="text-xs text-dark-500">Scopes: {key.scopes.length ? key.scopes.join(', ') : '*:read (legacy key)'}</p>
                  <p className="text-xs text-dark-400">
                    Created {new Date(key.created_at).toLocaleDateString()}
                    {key.expires_at ? ` · expires ${new Date(key.expires_at).toLocaleDateString()}` : ' · never expires'}
                  </p>
                </div>
                <Button
                  variant="ghost"
                  size="sm"
                  className="text-red-600"
                  onClick={() => {
                    if (window.confirm(`Revoke "${key.name}"? Clients using it will stop working.`)) revoke.mutate(key.id);
                  }}
                >
                  Revoke
                </Button>
              </div>
            ))}
          </div>
        )}
      </Card>

      <Modal isOpen={showCreate} onClose={() => setShowCreate(false)} title="Create API Key" size="md">
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (name.trim()) create.mutate();
          }}
        >
          <Input label="Key name" value={name} onChange={(e) => setName(e.target.value)} placeholder="CI pipeline" required />
          <Select
            label="Access"
            value={scopePreset}
            onChange={(e) => setScopePreset(e.target.value)}
            options={Object.entries(SCOPE_PRESETS).map(([value, preset]) => ({ value, label: preset.label }))}
          />
          <p className="text-xs text-dark-500 -mt-2">
            Keys never get more than your own role allows, and can never approve AI actions.
          </p>
          <Input label="Expires in (days)" type="number" min={0} value={expiresInDays} onChange={(e) => setExpiresInDays(e.target.value)} helperText="0 = never expires" />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="secondary" onClick={() => setShowCreate(false)}>Cancel</Button>
            <Button type="submit" loading={create.isPending} disabled={!name.trim()}>Create</Button>
          </div>
        </form>
      </Modal>

      <Modal isOpen={!!createdKey} onClose={() => setCreatedKey(null)} title="Your new API key" size="lg">
        <div className="space-y-4">
          <Alert variant="warning">
            <p className="text-sm">Copy it now. For security it is stored hashed and can't be shown again.</p>
          </Alert>
          <div className="flex items-center gap-2">
            <code className="bg-dark-50 px-3 py-2 rounded break-all text-sm flex-1">{createdKey}</code>
            <Button variant="secondary" onClick={() => createdKey && copy(createdKey)}>
              <Copy className="w-4 h-4" /> Copy
            </Button>
          </div>
          <div className="flex justify-end">
            <Button onClick={() => setCreatedKey(null)}>Done</Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
