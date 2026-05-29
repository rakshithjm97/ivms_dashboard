import React, { useEffect, useMemo, useState } from 'react';
import { MessageCircle, Satellite, X } from 'lucide-react';
import { fetchWithAuth } from '../utils/api';

type ChatAction = { label: string; url: string };
type ChatMessage = {
  role: 'user' | 'assistant';
  content: string;
  metadata?: { actions?: ChatAction[] };
};

type Props = {
  pageContext: string;
};

const LOCAL_SESSION_KEY = 'chatbot_session_id';

const ChatbotWidget: React.FC<Props> = ({ pageContext }) => {
  const [open, setOpen] = useState(false);
  const [sessionId, setSessionId] = useState<string>(() => localStorage.getItem(LOCAL_SESSION_KEY) || '');
  const [question, setQuestion] = useState('');
  const [loading, setLoading] = useState(false);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [fromDate, setFromDate] = useState('');
  const [toDate, setToDate] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    if (!open || !sessionId) return;
    const load = async () => {
      try {
        const res = await fetchWithAuth(`/api/chatbot/history?sessionId=${encodeURIComponent(sessionId)}&limit=120`);
        if (!res.ok) return;
        const js = await res.json();
        setMessages(Array.isArray(js.data) ? js.data : []);
      } catch {
        // ignore
      }
    };
    load();
  }, [open, sessionId]);

  const ask = async (q: string) => {
    const trimmed = q.trim();
    if (!trimmed) return;
    setLoading(true);
    setError('');
    setMessages((prev) => [...prev, { role: 'user', content: trimmed }]);
    setQuestion('');
    try {
      const res = await fetchWithAuth('/api/chatbot/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          sessionId: sessionId || undefined,
          question: trimmed,
          fromDate: fromDate || undefined,
          toDate: toDate || undefined,
          contextView: pageContext,
        }),
      });
      const js = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(js?.message || 'Assistant request failed');
      if (js.sessionId) {
        setSessionId(js.sessionId);
        localStorage.setItem(LOCAL_SESSION_KEY, js.sessionId);
      }
      setMessages((prev) => [...prev, { role: 'assistant', content: js.answer || 'No response.', metadata: { actions: js.actions || [] } }]);
    } catch (e: any) {
      setError(e?.message || 'Assistant request failed');
    } finally {
      setLoading(false);
    }
  };

  const downloadAction = async (action: ChatAction) => {
    try {
      const res = await fetchWithAuth(action.url, { method: 'GET' });
      if (!res.ok) throw new Error('Export failed');
      const blob = await res.blob();
      const disposition = res.headers.get('content-disposition') || '';
      const nameMatch = disposition.match(/filename\*?=(?:UTF-8''|")?([^";]+)/i);
      const fallback = action.url.split('/').pop()?.split('?')[0] || 'report';
      const fileName = decodeURIComponent((nameMatch?.[1] || fallback).replace(/"/g, ''));
      const href = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = href;
      a.download = fileName;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(href);
    } catch (e: any) {
      setError(e?.message || 'Download failed');
    }
  };

  const quickPrompts = useMemo(
    () => ['Show summary for this week', 'Export planner variance CSV', 'Export planner variance XLSX'],
    []
  );

  return (
    <>
      {open && (
        <div className="fixed bottom-6 right-6 z-40 w-[min(92vw,460px)]">
          <div className="bg-white border rounded-2xl shadow-xl overflow-hidden">
            <div className="p-3 border-b bg-gradient-to-r from-purple-700 to-pink-600 text-white flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Satellite size={18} />
                <div>
                  <div className="font-black text-sm">Satellite Assist</div>
                  <div className="text-[11px] text-white/85">Website-level assistant ({pageContext})</div>
                </div>
              </div>
              <button type="button" onClick={() => setOpen(false)} className="p-1 rounded hover:bg-white/15">
                <X size={16} />
              </button>
            </div>
            <div className="p-3 border-b grid grid-cols-2 gap-2">
              <input type="date" value={fromDate} onChange={(e) => setFromDate(e.target.value)} className="px-3 py-2 rounded-lg border border-gray-200 text-sm" />
              <input type="date" value={toDate} onChange={(e) => setToDate(e.target.value)} className="px-3 py-2 rounded-lg border border-gray-200 text-sm" />
            </div>
            <div className="p-3 border-b flex flex-wrap gap-2">
              {quickPrompts.map((p) => (
                <button
                  key={p}
                  type="button"
                  onClick={() => ask(p)}
                  className="text-[11px] font-bold px-2.5 py-1.5 rounded-lg border border-purple-200 bg-purple-50 text-purple-800 hover:bg-purple-100"
                >
                  {p}
                </button>
              ))}
            </div>
            <div className="p-3 h-[40vh] overflow-y-auto space-y-2">
              {messages.length === 0 && <div className="text-sm text-gray-500">Ask anything about reports/exports.</div>}
              {messages.map((m, idx) => (
                <div key={`${m.role}-${idx}`} className={m.role === 'user' ? 'text-right' : ''}>
                  <div className={`inline-block px-3 py-2 rounded-xl text-sm ${m.role === 'user' ? 'bg-gray-900 text-white' : 'bg-gray-100 text-gray-800'}`}>
                    {m.content}
                  </div>
                  {m.role === 'assistant' && m.metadata?.actions && m.metadata.actions.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-2">
                      {m.metadata.actions.map((a, i) => (
                        <button
                          type="button"
                          key={`${a.url}-${i}`}
                          onClick={() => downloadAction(a)}
                          className="text-[11px] font-bold px-2.5 py-1.5 rounded-lg border border-indigo-200 bg-indigo-50 text-indigo-800 hover:bg-indigo-100"
                        >
                          {a.label}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                ask(question);
              }}
              className="p-3 border-t flex gap-2"
            >
              <input
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="Ask report/export question"
                className="flex-1 px-3 py-2 rounded-lg border border-gray-300 text-sm"
              />
              <button type="submit" disabled={loading} className="px-3 py-2 rounded-lg bg-purple-700 text-white text-sm font-black disabled:opacity-50">
                {loading ? '...' : 'Ask'}
              </button>
            </form>
            {error && <div className="px-3 pb-2 text-xs text-red-600">{error}</div>}
          </div>
        </div>
      )}

      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="fixed bottom-6 right-6 z-40 rounded-full shadow-xl bg-gradient-to-r from-purple-700 to-pink-600 text-white w-14 h-14 flex items-center justify-center hover:opacity-95"
        title="Open assistant"
      >
        <MessageCircle size={22} />
      </button>
    </>
  );
};

export default ChatbotWidget;

