import React, { useEffect, useMemo, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { fetchWithAuth } from '../utils/api';
import TeamReport from './TeamReport';

const CHART_COLORS = ['#7c3aed', '#db2777', '#a855f7', '#ec4899', '#9333ea', '#f472b6'];

type Panel = 'compliance' | 'analytics';

const TeamLeadDashboard: React.FC<{ currentUser?: { role?: string }; initialPanel?: Panel }> = ({
  initialPanel = 'compliance',
}) => {
  const [panel, setPanel] = useState<Panel>(initialPanel);
  const [date, setDate] = useState<string>(new Date().toISOString().split('T')[0]);
  const [loading, setLoading] = useState(false);
  const [pods, setPods] = useState<any[]>([]);
  const [msg, setMsg] = useState('');

  useEffect(() => {
    setPanel(initialPanel);
  }, [initialPanel]);

  const load = async () => {
    setLoading(true);
    setMsg('');
    try {
      const res = await fetchWithAuth(`/api/teamlead/compliance?date=${date}`);
      if (!res.ok) throw new Error('Failed to load');
      const j = await res.json();
      setPods(Array.isArray(j.data) ? j.data : []);
    } catch (e: any) {
      setMsg(e?.message || 'Failed to load data');
      setPods([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, [date]);

  const complianceBarData = useMemo(
    () =>
      pods.map((p) => ({
        name: (p.podName || '').length > 24 ? `${String(p.podName).slice(0, 22)}…` : p.podName,
        fullName: p.podName,
        pct: Number(p.compliancePct) || 0,
      })),
    [pods]
  );

  const submittedVsMissing = useMemo(() => {
    let sub = 0;
    let miss = 0;
    for (const p of pods) {
      sub += Number(p.submitted) || 0;
      miss += Number(p.missing) || 0;
    }
    return [
      { name: 'Submitted', value: sub },
      { name: 'Missing', value: miss },
    ];
  }, [pods]);

  const followup = async (podName: string) => {
    const res = await fetchWithAuth('/api/teamlead/followup', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ date, podName }),
    });
    const j = await res.json();
    if (res.ok) setMsg(`Follow-up sent for ${podName}: ${j.sent} emails`);
    else setMsg(j?.message || 'Follow-up failed');
  };

  return (
    <div>
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 mb-6">
        <h2 className="text-2xl font-black">Team Lead Operations</h2>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setPanel('compliance')}
            className={`px-4 py-2 rounded-xl text-sm font-bold transition-colors ${
              panel === 'compliance'
                ? 'bg-gradient-to-r from-purple-700 to-pink-600 text-white shadow-sm'
                : 'bg-gray-100 text-gray-600 hover:bg-gray-200'
            }`}
          >
            Daily compliance
          </button>
          <button
            type="button"
            onClick={() => setPanel('analytics')}
            className={`px-4 py-2 rounded-xl text-sm font-bold transition-colors ${
              panel === 'analytics'
                ? 'bg-gradient-to-r from-purple-700 to-pink-600 text-white shadow-sm'
                : 'bg-gray-100 text-gray-600 hover:bg-gray-200'
            }`}
          >
            POD reports &amp; charts
          </button>
        </div>
      </div>

      {panel === 'analytics' && (
        <div className="rounded-2xl border border-purple-100 bg-purple-50/40 p-4 md:p-6 mb-2">
          <TeamReport embedded />
        </div>
      )}

      {panel === 'compliance' && (
        <>
          <div className="flex items-center justify-end mb-4">
            <div>
              <label className="text-[11px] font-black text-gray-500 uppercase tracking-widest block mb-1">Report date</label>
              <input type="date" value={date} onChange={(e) => setDate(e.target.value)} className="px-4 py-2 rounded-lg border" />
            </div>
          </div>
          {msg && <div className="mb-4 text-sm text-gray-700">{msg}</div>}
          {loading ? (
            <div className="text-gray-500">Loading...</div>
          ) : pods.length === 0 ? (
            <div className="text-gray-500 bg-white rounded-2xl p-8 border shadow-sm">No compliance data for selected date.</div>
          ) : (
            <>
              <div className="mb-6 grid grid-cols-1 lg:grid-cols-2 gap-6">
                <div className="bg-white border rounded-2xl shadow-sm p-4 md:p-6">
                  <h3 className="text-sm font-black text-gray-800 mb-1">Compliance by POD</h3>
                  <p className="text-xs text-gray-500 mb-4">% with tracker submitted for {date}</p>
                  <div className="h-[min(280px,32vh)] w-full">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={complianceBarData} margin={{ top: 8, right: 8, left: 4, bottom: 48 }}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#f3f4f6" vertical={false} />
                        <XAxis dataKey="name" tick={{ fontSize: 10 }} angle={-25} textAnchor="end" height={52} />
                        <YAxis domain={[0, 100]} tick={{ fontSize: 11 }} tickFormatter={(v) => `${v}%`} />
                        <Tooltip
                          formatter={(v: number) => [`${v}%`, 'Compliance']}
                          labelFormatter={(_, p) =>
                            (Array.isArray(p) && p[0] && (p[0] as { payload?: { fullName?: string } }).payload?.fullName) || ''
                          }
                        />
                        <Bar dataKey="pct" radius={[6, 6, 0, 0]} maxBarSize={40}>
                          {complianceBarData.map((_, i) => (
                            <Cell key={`c-${i}`} fill={CHART_COLORS[i % CHART_COLORS.length]} />
                          ))}
                        </Bar>
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </div>
                <div className="bg-white border rounded-2xl shadow-sm p-4 md:p-6">
                  <h3 className="text-sm font-black text-gray-800 mb-1">Submitted vs missing</h3>
                  <p className="text-xs text-gray-500 mb-4">All members across your PODs on {date}</p>
                  <div className="h-[min(280px,32vh)] w-full">
                    <ResponsiveContainer width="100%" height="100%">
                      <PieChart>
                        <Pie
                          data={submittedVsMissing}
                          dataKey="value"
                          nameKey="name"
                          cx="50%"
                          cy="50%"
                          innerRadius={48}
                          outerRadius={80}
                          paddingAngle={3}
                          label={({ name, value }) => `${name}: ${value}`}
                        >
                          {submittedVsMissing.map((_, i) => (
                            <Cell key={i} fill={i === 0 ? '#7c3aed' : '#db2777'} stroke="#fff" strokeWidth={1} />
                          ))}
                        </Pie>
                        <Tooltip />
                        <Legend />
                      </PieChart>
                    </ResponsiveContainer>
                  </div>
                </div>
              </div>

              <div className="space-y-5">
                {pods.map((p) => (
                  <div key={p.podName} className="bg-white border rounded-2xl shadow-sm p-5">
                    <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
                      <div>
                        <div className="font-black text-lg">{p.podName}</div>
                        <div className="text-xs text-gray-500">Compliance: {p.compliancePct}%</div>
                      </div>
                      <div className="text-sm text-gray-700">
                        Total: {p.total} | Submitted: {p.submitted} | Missing: <span className="font-black text-red-600">{p.missing}</span>
                      </div>
                      <button onClick={() => followup(p.podName)} className="px-4 py-2 rounded-lg bg-indigo-600 text-white text-sm font-bold">
                        Follow Up Missing
                      </button>
                    </div>
                    <div className="overflow-x-auto">
                      <table className="w-full text-sm">
                        <thead>
                          <tr className="text-left text-xs text-gray-500 uppercase">
                            <th className="py-2">Name</th>
                            <th className="py-2">Email</th>
                            <th className="py-2">Status</th>
                          </tr>
                        </thead>
                        <tbody>
                          {p.members.map((m: any) => (
                            <tr key={`${p.podName}-${m.email}`} className="border-t">
                              <td className="py-2">{m.name}</td>
                              <td className="py-2 text-gray-500">{m.email}</td>
                              <td className="py-2">{m.submitted ? 'Submitted' : 'Missing'}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                ))}
              </div>
            </>
          )}
        </>
      )}
    </div>
  );
};

export default TeamLeadDashboard;
