import { useQuery } from '@tanstack/react-query';
import { CheckCircle2, Circle } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Card } from '../../components/ui';
import { api } from '../../api/client';

/** First-run checklist computed from real data; disappears once everything is set up. */
export function OnboardingCard() {
  const { data } = useQuery({ queryKey: ['onboarding'], queryFn: () => api.getOnboarding(), retry: false });
  if (!data || data.done === data.total) return null;
  return (
    <Card>
      <div className="mb-3 flex items-center justify-between">
        <h3 className="font-medium text-dark-900">Getting started</h3>
        <span className="text-sm text-dark-600">
          {data.done} of {data.total} done
        </span>
      </div>
      <div className="mb-4 h-2 overflow-hidden rounded bg-dark-100">
        <div className="h-full bg-primary-600" style={{ width: `${(100 * data.done) / data.total}%` }} />
      </div>
      <ul className="space-y-2">
        {data.steps.map((step) => (
          <li key={step.id} className="flex items-start gap-2 text-sm">
            {step.done ? (
              <CheckCircle2 className="mt-0.5 h-4 w-4 text-green-600" aria-label="done" />
            ) : (
              <Circle className="mt-0.5 h-4 w-4 text-dark-400" aria-label="to do" />
            )}
            <div>
              <Link to={step.link} className={step.done ? 'text-dark-500 line-through' : 'font-medium text-primary-700'}>
                {step.title}
              </Link>
              {!step.done && <p className="text-dark-600">{step.hint}</p>}
            </div>
          </li>
        ))}
      </ul>
    </Card>
  );
}
