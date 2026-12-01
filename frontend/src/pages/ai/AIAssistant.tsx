import { Card, Button, Input, LoadingSpinner } from '../../components/ui';
import { Send, Bot, MessageSquare, Plus, Stethoscope, Shield, Network, Loader2, Check, X, ShieldCheck } from 'lucide-react';
import { useState, useRef, useEffect, useCallback } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../../api/client';
import { clsx } from 'clsx';
import { toast } from '../../stores/toast';
import { describeError } from '../../stores/auth';
import type { AIPendingAction } from '../../types/api';

interface Message {
  id: string;
  role: 'user' | 'assistant' | 'tool';
  content: string;
  tool_calls?: any[];
  tool_results?: any[];
  timestamp: Date;
}

/** Minimal markdown: render **bold** spans (the assistant formats headings this way). */
function renderInline(text: string) {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, index) =>
    part.startsWith('**') && part.endsWith('**') ? <strong key={index}>{part.slice(2, -2)}</strong> : part,
  );
}

export default function AIAssistant() {
  const [selectedConversation, setActiveConversation] = useState<string | null>(null);
  const [createdConversations, setConversations] = useState<any[]>([]);
  const [input, setInput] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [messages, setMessages] = useState<Message[]>([]);
  const [showNewChat, setShowNewChat] = useState(false);
  const [newChatTitle, setNewChatTitle] = useState('');
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const skipNextLoadRef = useRef(false);
  const queryClient = useQueryClient();

  const { data: convos, isLoading: convosLoading } = useQuery({
    queryKey: ['ai', 'conversations'],
    queryFn: () => api.getConversations(),
  });
  // Derived, not copied into state: the server list plus chats created here that the list has not caught up with yet.
  const serverConversations: any[] = convos?.items ?? [];
  const conversations = [...createdConversations.filter((c) => !serverConversations.some((s) => s.id === c.id)), ...serverConversations];
  const activeConversation: string | null = selectedConversation ?? serverConversations[0]?.id ?? null;

  const sendMessageMutation = useMutation({
    mutationFn: async (content: string) => {
      let conversationId = activeConversation;
      if (!conversationId) {
        // First message without a selected chat: start one titled after the question.
        const conv = await api.createConversation({ title: content.slice(0, 80) });
        setConversations(prev => [conv, ...prev]);
        conversationId = conv.id;
        skipNextLoadRef.current = true; // keep the optimistic user message on screen
        setActiveConversation(conv.id);
      }
      return api.sendMessage(conversationId, content);
    },
    onSuccess: (response) => {
      setIsLoading(false);
      setMessages(prev => [...prev, { id: response.id, role: 'assistant', content: response.content || '', tool_calls: response.tool_calls, timestamp: new Date() }]);
      queryClient.invalidateQueries({ queryKey: ['ai', 'conversations'] });
      queryClient.invalidateQueries({ queryKey: ['ai', 'actions'] });
    },
    onError: (error: unknown) => {
      setIsLoading(false);
      toast.error('Failed to send message', describeError(error, 'The assistant is unavailable'));
    },
  });

  const loadMessages = useCallback((conversationId: string) => {
    api.getConversation(conversationId).then(conv => {
      setMessages(conv.messages?.map((m: any) => ({
        id: m.id,
        role: m.role,
        content: m.content || '',
        tool_calls: m.tool_calls,
        tool_results: m.tool_results,
        timestamp: new Date(m.created_at),
      })) || []);
    });
  }, []);

  useEffect(() => {
    if (skipNextLoadRef.current) {
      skipNextLoadRef.current = false;
      return;
    }
    if (activeConversation) loadMessages(activeConversation);
  }, [activeConversation, loadMessages]);

  // Changes the assistant proposed (here or through MCP) wait for a human decision.
  const { data: pendingActions = [] } = useQuery({
    queryKey: ['ai', 'actions', 'pending'],
    queryFn: () => api.getAIActions({ status: 'pending' }),
    refetchInterval: 30_000,
  });
  const conversationActions = pendingActions.filter((action) => action.conversation_id && action.conversation_id === activeConversation);
  const otherActions = pendingActions.filter((action) => !action.conversation_id || action.conversation_id !== activeConversation);

  const decide = useMutation({
    mutationFn: ({ action, approve }: { action: AIPendingAction; approve: boolean }) =>
      approve ? api.approveAIAction(action.id) : api.rejectAIAction(action.id),
    onSuccess: (action) => {
      if (action.status === 'approved') toast.success('Action executed', action.summary);
      else if (action.status === 'failed') toast.error('Action failed', action.error ?? action.summary);
      else toast.info('Action rejected', action.summary);
      queryClient.invalidateQueries({ queryKey: ['ai', 'actions'] });
      if (action.conversation_id && action.conversation_id === activeConversation) loadMessages(action.conversation_id);
    },
    onError: (error) => {
      toast.error('Could not update the action', describeError(error, 'Request failed'));
      queryClient.invalidateQueries({ queryKey: ['ai', 'actions'] });
    },
  });

  const actionCard = (action: AIPendingAction, compact = false) => (
    <div key={action.id} className="border border-amber-200 bg-amber-50 rounded-lg p-3 text-sm">
      <div className="flex items-start gap-2">
        <ShieldCheck className="w-4 h-4 text-amber-600 mt-0.5 flex-shrink-0" />
        <div className="min-w-0 flex-1">
          <p className="font-medium text-dark-900 break-words">{action.summary}</p>
          <p className="text-xs text-dark-500 mt-0.5">
            {action.tool_name} · {action.source === 'mcp' ? 'requested via MCP' : 'proposed by the assistant'} ·{' '}
            {new Date(action.created_at).toLocaleTimeString()}
          </p>
        </div>
      </div>
      <div className={clsx('flex gap-2 mt-2', compact ? '' : 'justify-end')}>
        <Button size="sm" onClick={() => decide.mutate({ action, approve: true })} disabled={decide.isPending}>
          <Check className="w-4 h-4" /> Approve
        </Button>
        <Button size="sm" variant="secondary" onClick={() => decide.mutate({ action, approve: false })} disabled={decide.isPending}>
          <X className="w-4 h-4" /> Reject
        </Button>
      </div>
    </div>
  );

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  const sendText = (text: string) => {
    const content = text.trim();
    if (!content || isLoading) return;
    setMessages(prev => [...prev, { id: Date.now().toString(), role: 'user', content, timestamp: new Date() }]);
    setInput('');
    setIsLoading(true);
    sendMessageMutation.mutate(content);
  };

  const handleSend = (e: React.FormEvent) => {
    e.preventDefault();
    sendText(input);
  };

  const handleNewChat = async () => {
    try {
      const conv = await api.createConversation({ title: newChatTitle.trim() || undefined });
      setConversations(prev => [conv, ...prev]);
      setActiveConversation(conv.id);
      setShowNewChat(false);
      setNewChatTitle('');
    } catch {
      toast.error('Failed to create conversation');
    }
  };

  return (
    <div className="h-[calc(100vh-8rem)] flex flex-col">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 mb-6">
        <div>
          <h1 className="text-2xl font-bold text-dark-900">AI Network Assistant</h1>
          <p className="text-dark-600">Ask questions about your network in natural language</p>
        </div>
        <Button onClick={() => setShowNewChat(true)}>
          <Plus className="w-4 h-4" />
          New Chat
        </Button>
      </div>

      <div className="flex-1 flex overflow-hidden">
        {/* Sidebar - Conversations */}
        <div className="hidden lg:flex lg:w-80 border-r border-dark-200 flex-col h-full">
          <div className="p-4 border-b border-dark-200">
            <h3 className="font-semibold text-dark-900">Conversations</h3>
          </div>
          <div className="flex-1 overflow-y-auto p-2 space-y-1">
            {convosLoading ? (
              <LoadingSpinner />
            ) : conversations.length === 0 ? (
              <div className="text-center py-8 text-dark-500">
                <MessageSquare className="w-8 h-8 mx-auto mb-2 text-dark-300" />
                <p>No conversations yet</p>
                <Button variant="ghost" size="sm" className="mt-2" onClick={() => setShowNewChat(true)}>
                  Start a new chat
                </Button>
              </div>
            ) : (
              conversations.map((conv: any) => (
                <button
                  key={conv.id}
                  onClick={() => setActiveConversation(conv.id)}
                  className={clsx(
                    'w-full text-left p-3 rounded-lg text-sm transition-colors',
                    activeConversation === conv.id
                      ? 'bg-primary-50 text-primary-700'
                      : 'text-dark-600 hover:bg-dark-100'
                  )}
                >
                  <p className="font-medium truncate">{conv.title || 'Untitled'}</p>
                  <p className="text-xs text-dark-400 truncate mt-1">
                    {new Date(conv.updated_at).toLocaleDateString()}
                  </p>
                </button>
              ))
            )}
          </div>
          {otherActions.length > 0 && (
            <div className="p-3 border-t border-dark-200 space-y-2 max-h-72 overflow-y-auto">
              <p className="text-xs font-semibold uppercase tracking-wide text-dark-500">
                Approval queue ({otherActions.length})
              </p>
              {otherActions.map((action) => actionCard(action, true))}
            </div>
          )}
          <div className="p-4 border-t border-dark-200">
            <Button variant="ghost" className="w-full" onClick={() => setShowNewChat(true)}>
              <Plus className="w-4 h-4 mr-2" />
              New Chat
            </Button>
          </div>
        </div>

        {/* Chat Area */}
        <div className="flex-1 flex flex-col min-w-0">
          <div className="flex-1 overflow-y-auto p-6 space-y-6">
            {messages.length === 0 && !activeConversation ? (
              <div className="flex-1 flex flex-col items-center justify-center text-center">
                <Bot className="w-16 h-16 text-dark-200 mb-4" />
                <h2 className="text-xl font-semibold text-dark-900 mb-2">Welcome to NetSphere AI</h2>
                <p className="text-dark-500 max-w-md mb-6">
                  Ask me anything about your network topology, IP allocations, security alerts, or run diagnostics.
                </p>
                <div className="grid gap-3 sm:grid-cols-2 max-w-md">
                  <Button variant="secondary" className="justify-start gap-2" onClick={() => sendText('Give me a network health overview')}>
                    <MessageSquare className="w-4 h-4" />
                    "Give me a network health overview"
                  </Button>
                  <Button variant="secondary" className="justify-start gap-2" onClick={() => sendText('Run diagnostics on router-01')}>
                    <Stethoscope className="w-4 h-4" />
                    "Run diagnostics on router-01"
                  </Button>
                  <Button variant="secondary" className="justify-start gap-2" onClick={() => sendText('Show me critical security alerts')}>
                    <Shield className="w-4 h-4" />
                    "Show me critical security alerts"
                  </Button>
                  <Button variant="secondary" className="justify-start gap-2" onClick={() => sendText('Put web-01 into maintenance')}>
                    <Network className="w-4 h-4" />
                    "Put web-01 into maintenance"
                  </Button>
                </div>
              </div>
            ) : (
              <>
                {messages.filter((msg) => msg.role !== 'tool' && (msg.content || msg.role === 'user')).map((msg) => (
                  <div key={msg.id} className={clsx('flex gap-3', msg.role === 'user' ? 'flex-row-reverse' : '')}>
                    <div className={clsx('w-8 h-8 rounded-full flex items-center justify-center flex-shrink-0', msg.role === 'user' ? 'bg-primary-100 text-primary-600' : 'bg-dark-100 text-dark-600')}>
                      {msg.role === 'user' ? (
                        <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M16 7a4 4 0 11-8 0 4 4 0 018 0zM12 14a7 7 0 00-7 7h14a7 7 0 00-7-7z" /></svg>
                      ) : (
                        <Bot className="w-5 h-5" />
                      )}
                    </div>
                    <div className={clsx('max-w-[70%]', msg.role === 'user' ? 'text-right' : '')}>
                      <div className={clsx('px-4 py-2 rounded-2xl', msg.role === 'user' ? 'bg-primary-600 text-white rounded-tr-none' : 'bg-dark-100 text-dark-900 rounded-tl-none')}>
                        <p className="whitespace-pre-wrap">{renderInline(msg.content)}</p>
                      </div>
                      {msg.role === 'assistant' && (msg.tool_calls?.length ?? 0) > 0 && (
                        <p className="text-xs mt-1 text-dark-400">
                          Used: {msg.tool_calls!.map((call: any) => call?.function?.name ?? call?.name).filter(Boolean).join(', ')}
                        </p>
                      )}
                      <p className={clsx('text-xs mt-1', msg.role === 'user' ? 'text-right text-dark-400' : 'text-dark-400')}>
                        {msg.timestamp.toLocaleTimeString()}
                      </p>
                    </div>
                  </div>
                ))}
                {isLoading && (
                  <div className="flex gap-3">
                    <div className="w-8 h-8 rounded-full bg-dark-100 flex items-center justify-center flex-shrink-0">
                      <Bot className="w-5 h-5 text-dark-600" />
                    </div>
                    <div className="bg-dark-100 px-4 py-2 rounded-2xl rounded-tl-none">
                      <div className="flex gap-1">
                        <Loader2 className="w-4 h-4 animate-spin text-dark-400" />
                        <Loader2 className="w-4 h-4 animate-spin text-dark-400" style={{animationDelay: '100ms'}} />
                        <Loader2 className="w-4 h-4 animate-spin text-dark-400" style={{animationDelay: '200ms'}} />
                      </div>
                    </div>
                  </div>
                )}
                <div ref={messagesEndRef} />
              </>
            )}
          </div>

          {conversationActions.length > 0 && (
            <div className="border-t border-dark-200 p-4 space-y-2 bg-white">
              <p className="text-xs font-semibold uppercase tracking-wide text-dark-500">Waiting for your approval</p>
              {conversationActions.map((action) => actionCard(action))}
            </div>
          )}

          {/* Input Area */}
          <div className="border-t border-dark-200 p-4">
            <form onSubmit={handleSend} className="flex gap-3">
              <Input
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder="Ask about your network..."
                disabled={isLoading}
                className="flex-1"
              />
              <Button type="submit" disabled={isLoading || !input.trim()} size="lg">
                <Send className="w-5 h-5" />
              </Button>
            </form>
            <p className="text-xs text-dark-400 mt-2 text-center">
              AI responses are based on your network data. Verify critical information before acting.
            </p>
          </div>
        </div>
      </div>

      {/* New Chat Modal */}
      {showNewChat && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50" onClick={() => setShowNewChat(false)}>
          <div className="w-full max-w-md" onClick={(e) => e.stopPropagation()}>
            <Card className="w-full">
              <h2 className="text-lg font-semibold mb-4">New Conversation</h2>
              <Input
                label="Title (optional)"
                value={newChatTitle}
                onChange={(e) => setNewChatTitle(e.target.value)}
                placeholder="Enter conversation title"
              />
              <div className="flex gap-2 mt-4">
                <Button variant="secondary" onClick={() => setShowNewChat(false)} className="flex-1">Cancel</Button>
                <Button onClick={handleNewChat} className="flex-1">Create</Button>
              </div>
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}

// Need to import toast