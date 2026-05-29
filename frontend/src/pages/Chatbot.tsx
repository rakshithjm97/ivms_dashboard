import React, { useEffect, useMemo, useState } from 'react';
import { Satellite } from 'lucide-react';
import { API_BASE, fetchWithAuth } from '../utils/api';

type ChatAction = { label: string; url: string };
type ChatMessage = {
  id?: string;
  role: 'user' | 'assistant';
  content: string;
  createdAt?: string;
  metadata?: { actions?: ChatAction[] };
};

const LOCAL_SESSION_KEY = 'chatbot_session_id';

const Chatbot: React.FC = () => {
  const [sessionId, setSessionId] = useState<string>(() => localStorage.getItem(LOCAL_SESSION_KEY) || '');
  const [question, setQuestion] = useState('');
  const [loading, setLoading] = useState(false);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [fromDate, setFromDate] = useState('');
  const [toDate, setToDate] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    const load = async () => {
      if (!sessionId) return;
      try {
        const res = await fetchWithAuth(`/api/chatbot/history?sessionId=${encodeURIComponent(sessionId)}&limit=120`);
        if (!res.ok) return;
        const js = await res.json();
        setMessages(Array.isArray(js.data) ? js.data : []);
      } catch {
        // non-blocking
      }
    };
    load();
  }, [sessionId]);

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
        }),
      });
      const js = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(js?.message || 'Assistant request failed');
      if (js.sessionId) {
        setSessionId(js.sessionId);
        localStorage.setItem(LOCAL_SESSION_KEY, js.sessionId);
      }
      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          content: js.answer || 'No response.',
          metadata: { actions: js.actions || [] },
        },
      ]);
    } catch (e: any) {
      setError(e?.message || 'Assistant request failed');
    } finally {
      setLoading(false);
    }
  };

  const quickPrompts = useMemo(
    () => [
      'Show summary for this week',
      'Export planner variance CSV',
      'Export planner variance XLSX for 2026-05-01 to 2026-05-08',
    ],
    []
  );

  return (
    <div>
      <h2 className="text-2xl font-black mb-2">Chat Assistant</h2>
      <p className="text-sm text-gray-500 mb-6">
        Ask for tracker summaries, POD-level insight, and export links. Chat is stored per user session.
      </p>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        <div className="lg:col-span-4 space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-1 gap-3">
            <div>
              <label className="text-[11px] font-black text-gray-500 uppercase tracking-widest ml-1 mb-1 block">From</label>
              <input
                type="date"
                value={fromDate}
                onChange={(e) => setFromDate(e.target.value)}
                className="w-full px-4 py-3 rounded-lg border border-gray-200"
              />
            </div>
            <div>
              <label className="text-[11px] font-black text-gray-500 uppercase tracking-widest ml-1 mb-1 block">To</label>
              <input
                type="date"
                value={toDate}
                onChange={(e) => setToDate(e.target.value)}
                className="w-full px-4 py-3 rounded-lg border border-gray-200"
              />
            </div>
          </div>

          <div className="flex flex-wrap gap-2">
            {quickPrompts.map((p) => (
              <button
                key={p}
                type="button"
                onClick={() => ask(p)}
                className="text-xs font-bold px-3 py-2 rounded-lg border border-purple-200 bg-purple-50 text-purple-800 hover:bg-purple-100"
              >
                {p}
              </button>
            ))}
          </div>
        </div>

        <div className="lg:col-span-8 lg:ml-auto w-full">
          <div className="bg-white border rounded-2xl shadow-sm p-4 h-[58vh] overflow-y-auto space-y-3">
            {messages.length === 0 && <div className="text-sm text-gray-500">Start by asking a report question.</div>}
            {messages.map((m, idx) => (
              <div key={`${m.role}-${idx}`} className={`max-w-[90%] ${m.role === 'user' ? 'ml-auto text-right' : ''}`}>
                <div
                  className={`inline-block px-4 py-3 rounded-2xl text-sm ${
                    m.role === 'user' ? 'bg-gray-900 text-white' : 'bg-gray-100 text-gray-800'
                  }`}
                >
                  {m.content}
                </div>
                {m.role === 'assistant' && m.metadata?.actions && m.metadata.actions.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-2">
                    {m.metadata.actions.map((a, i) => (
                      <a
                        key={`${a.url}-${i}`}
                        href={`${API_BASE}${a.url}`}
                        target="_blank"
                        rel="noreferrer"
                        className="text-xs font-bold px-3 py-2 rounded-lg border border-indigo-200 bg-indigo-50 text-indigo-800 hover:bg-indigo-100"
                      >
                        {a.label}
                      </a>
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
            className="mt-4 flex gap-2"
          >
            <input
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="Ask: export variance csv for this week"
              className="flex-1 px-4 py-3 rounded-xl border border-gray-300"
            />
            <button
              type="submit"
              disabled={loading}
              className="px-5 py-3 rounded-xl bg-gradient-to-r from-purple-700 to-pink-600 text-white font-black disabled:opacity-50"
            >
              {loading ? 'Thinking…' : 'Ask'}
            </button>
          </form>
          {error && <div className="mt-2 text-sm text-red-600">{error}</div>}
          <div className="mt-3 flex justify-end">
            <div className="w-full md:w-auto md:min-w-[290px] rounded-2xl border border-purple-200 bg-gradient-to-br from-purple-700 to-pink-600 p-3 text-white relative overflow-hidden">
              <div className="absolute -top-10 -right-8 w-24 h-24 rounded-full border border-white/20" />
              <div className="absolute -top-16 -right-14 w-36 h-36 rounded-full border border-white/10" />
              <div className="relative flex items-center gap-3">
                <div className="w-9 h-9 rounded-xl bg-white/15 flex items-center justify-center">
                  <Satellite size={18} />
                </div>
                <div>
                  <div className="font-black text-sm">Satellite Assist</div>
                  <div className="text-xs text-white/80">Live report helper and export navigator</div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

export default Chatbot;

