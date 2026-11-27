import { useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { Lock, ArrowLeft } from 'lucide-react';
import { Button, Input, Card } from '../../components/ui';
import { useAuth } from '../../stores/auth';
import { toast } from '../../stores/toast';
import { Link } from 'react-router-dom';

const mfaSchema = z.object({
  code: z
    .string()
    .trim()
    .regex(/^(\d{6}|[0-9A-Fa-f]{8})$/, 'Enter the 6-digit code or an 8-character backup code'),
});

type MFAForm = z.infer<typeof mfaSchema>;

export default function MFAVerify() {
  const mfaToken = sessionStorage.getItem('mfa_token');
  const navigate = useNavigate();
  const { isLoading, completeMFALogin } = useAuth();

  useEffect(() => {
    // Reached without a pending password step (e.g. page refresh after expiry).
    if (!mfaToken) navigate('/login', { replace: true });
  }, [mfaToken, navigate]);
  const { register, handleSubmit, formState: { errors } } = useForm<MFAForm>({
    resolver: zodResolver(mfaSchema),
  });

  const onSubmit = async (data: MFAForm) => {
    if (!mfaToken) return;
    try {
      await completeMFALogin(mfaToken, data.code);
      toast.success('Welcome back!', 'Two-factor verification complete.');
      navigate('/');
    } catch (error: unknown) {
      const message = error instanceof Error ? error.message : 'MFA verification failed';
      toast.error('Verification failed', message);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-dark-50 px-4 py-12">
      <Card className="w-full max-w-md" padding="lg">
        <div className="text-center mb-8">
          <Link to="/login" className="inline-flex items-center gap-2 text-dark-500 hover:text-dark-700 mb-6">
            <ArrowLeft className="w-5 h-5" />
            Back to login
          </Link>
          <div className="w-12 h-12 rounded-full bg-primary-100 flex items-center justify-center mx-auto mb-4">
            <Lock className="w-6 h-6 text-primary-600" />
          </div>
          <h1 className="text-2xl font-bold text-dark-900">Verify MFA</h1>
          <p className="mt-2 text-dark-600">Enter the 6-digit code from your authenticator app</p>
        </div>

        <form onSubmit={handleSubmit(onSubmit)} className="space-y-5">
          <Input
            label="MFA Code"
            type="text"
            placeholder="123456"
            maxLength={8}
            autoComplete="one-time-code"
            inputMode="numeric"
            {...register('code')}
            error={errors.code?.message}
            leftIcon={<Lock className="w-5 h-5 text-dark-400" />}
            helperText="6-digit authenticator code, or one of your backup codes"
          />

          <Button type="submit" className="w-full" size="lg" loading={isLoading}>
            Verify
          </Button>
        </form>

        <div className="mt-6 text-center">
          <p className="text-dark-600 text-sm">
            Lost your device? Enter one of the 8-character backup codes you saved when enabling MFA.
          </p>
        </div>
      </Card>
    </div>
  );
}