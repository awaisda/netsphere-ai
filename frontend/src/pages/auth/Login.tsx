import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { Lock, Mail, Eye, EyeOff } from 'lucide-react';
import { Button, Input, Card } from '../../components/ui';
import { useAuth } from '../../stores/auth';
import { toast } from '../../stores/toast';
import { api } from '../../api/client';

const loginSchema = z.object({
  username: z.string().min(1, 'Username or email is required'),
  password: z.string().min(1, 'Password is required'),
});

type LoginForm = z.infer<typeof loginSchema>;

export default function Login() {
  const [showPassword, setShowPassword] = useState(false);
  const { login, loginWithTokens, isLoading } = useAuth();
  const navigate = useNavigate();
  const [ssoEnabled, setSsoEnabled] = useState(false);

  useEffect(() => {
    // Single sign-on returns here with the tokens in the URL fragment (never sent to a server).
    const fragment = new URLSearchParams(window.location.hash.slice(1));
    const accessToken = fragment.get('access_token');
    const refreshToken = fragment.get('refresh_token');
    if (accessToken && refreshToken) {
      window.history.replaceState(null, '', window.location.pathname); // drop the tokens from the address bar
      void loginWithTokens(accessToken, refreshToken).then(() => navigate('/'));
      return;
    }
    api.getSsoEnabled().then(setSsoEnabled).catch(() => setSsoEnabled(false));
  }, [loginWithTokens, navigate]);
  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<LoginForm>({
    resolver: zodResolver(loginSchema),
  });

  const onSubmit = async (data: LoginForm) => {
    try {
      const outcome = await login(data.username, data.password);
      if (outcome === 'mfa') {
        navigate('/mfa/verify');
        return;
      }
      toast.success('Welcome back!', 'You have been successfully logged in.');
      navigate('/');
    } catch (error: unknown) {
      const message = error instanceof Error ? error.message : 'Login failed';
      toast.error('Login failed', message);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-dark-50 px-4 py-12">
      <Card className="w-full max-w-md" padding="lg">
        <div className="text-center mb-8">
          <h1 className="text-2xl font-bold text-dark-900">Welcome to NetSphere AI</h1>
          <p className="mt-2 text-dark-600">Sign in to your account</p>
        </div>

        <form onSubmit={handleSubmit(onSubmit)} className="space-y-5">
          <Input
            label="Username or Email"
            type="text"
            placeholder="Enter your username or email"
            {...register('username')}
            error={errors.username?.message}
            leftIcon={<Mail className="w-5 h-5 text-dark-400" />}
          />

          <Input
            label="Password"
            type={showPassword ? 'text' : 'password'}
            placeholder="Enter your password"
            {...register('password')}
            error={errors.password?.message}
            leftIcon={<Lock className="w-5 h-5 text-dark-400" />}
            rightIcon={
              <button
                type="button"
                onClick={() => setShowPassword(!showPassword)}
                className="text-dark-400 hover:text-dark-600"
                aria-label={showPassword ? 'Hide password' : 'Show password'}
              >
                {showPassword ? <EyeOff className="w-5 h-5" /> : <Eye className="w-5 h-5" />}
              </button>
            }
          />

          <div className="flex items-center justify-between">
            <label className="flex items-center gap-2">
              <input type="checkbox" className="w-4 h-4 rounded border-dark-300 text-primary-600 focus:ring-primary-500" />
              <span className="text-sm text-dark-600">Remember me</span>
            </label>
            <Link to="/forgot-password" className="text-sm text-primary-600 hover:text-primary-700">
              Forgot password?
            </Link>
          </div>

          <Button type="submit" className="w-full" size="lg" loading={isLoading}>
            Sign In
          </Button>
        </form>

        {ssoEnabled && (
          <Button
            type="button"
            variant="secondary"
            className="mt-4 w-full"
            size="lg"
            onClick={() => {
              window.location.href = '/api/v1/auth/sso/login';
            }}
          >
            Sign in with single sign-on
          </Button>
        )}

        <div className="mt-6 text-center">
          <p className="text-dark-600">
            Don't have an account?{' '}
            <Link to="/register" className="text-primary-600 hover:text-primary-700 font-medium">
              Sign up
            </Link>
          </p>
        </div>
      </Card>
    </div>
  );
}