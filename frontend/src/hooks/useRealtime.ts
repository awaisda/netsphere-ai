import { useEffect, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from '../stores/toast';

export type RealtimeStatus = 'connecting' | 'open' | 'closed';

interface RealtimeMessage {
  type: string;
  data?: Record<string, unknown>;
  timestamp?: string;
}

/** Which React Query caches each server event makes stale. */
const INVALIDATIONS: Record<string, string[][]> = {
  'diagnostic.completed': [['diagnostics']],
  'automation.completed': [['automation']],
  'simulation.status': [['simulation']],
  'cloud.synced': [['cloud']],
  'alert.created': [['monitoring'], ['alerts']],
  'alert.updated': [['monitoring'], ['alerts']],
  'alert.acknowledged': [['monitoring'], ['alerts']],
  'security.alert.updated': [['security'], ['security-alerts']],
  'node.status': [['topology']],
  'ai.action.pending': [['ai', 'actions']],
  'ai.action.resolved': [['ai', 'actions'], ['ai', 'conversation'], ['topology'], ['monitoring'], ['security'], ['automation']],
};

function websocketUrl(): string {
  const base = import.meta.env.VITE_WS_URL as string | undefined;
  if (base) return base;
  const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws';
  return `${scheme}://${window.location.host}/api/v1/ws`;
}

/**
 * Keeps one authenticated WebSocket open while the user is signed in and
 * refreshes affected queries when the backend pushes events. Reconnects with
 * exponential backoff (max 30s).
 */
export function useRealtime(enabled: boolean): RealtimeStatus {
  const queryClient = useQueryClient();
  const [status, setStatus] = useState<RealtimeStatus>('closed');
  const retryRef = useRef(0);

  useEffect(() => {
    if (!enabled) return;
    let socket: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;

    const connect = () => {
      const token = localStorage.getItem('access_token');
      if (!token || stopped) return;
      setStatus('connecting');
      socket = new WebSocket(websocketUrl());

      socket.onopen = () => {
        // Authenticate with a message so the token never appears in URLs/logs.
        socket?.send(JSON.stringify({ type: 'auth', token: localStorage.getItem('access_token') }));
      };

      socket.onmessage = (event) => {
        let message: RealtimeMessage;
        try {
          message = JSON.parse(event.data as string) as RealtimeMessage;
        } catch {
          return;
        }
        if (message.type === 'connected') {
          retryRef.current = 0;
          setStatus('open');
          return;
        }
        INVALIDATIONS[message.type]?.forEach((queryKey) => queryClient.invalidateQueries({ queryKey }));

        const data = message.data ?? {};
        if (message.type === 'diagnostic.completed') {
          toast.info('Diagnostic run finished', String(data.problem_summary ?? ''));
        } else if (message.type === 'automation.completed') {
          const failed = data.status === 'failed';
          (failed ? toast.error : toast.success)(
            failed ? 'Automation run failed' : 'Automation run completed',
            String((failed ? data.error : data.summary) ?? ''),
          );
        } else if (message.type === 'alert.created') {
          toast.warning('New alert', String(data.metric_name ?? data.title ?? ''));
        }
      };

      socket.onclose = () => {
        setStatus('closed');
        if (stopped) return;
        const delay = Math.min(30_000, 1_000 * 2 ** retryRef.current);
        retryRef.current += 1;
        timer = setTimeout(connect, delay);
      };
    };

    connect();
    return () => {
      stopped = true;
      if (timer) clearTimeout(timer);
      socket?.close();
    };
  }, [enabled, queryClient]);

  return status;
}
