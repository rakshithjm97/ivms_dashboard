import React, { useEffect, useMemo, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { fetchWithAuth } from '../utils/api';

type MemberRow = {
  email: string;
  name: string;
  entries: number;
  totalHours: number;
  avgHoursPerEntry: number;
};

type PodBlock = {
  podName: string;
  podTotalHours: number;
  memberCount: number;
  members: MemberRow[];
};

const CHART_COLORS = ['#7c3aed', '#db2777', '#a855f7', '#ec4899', '#9333ea', '#f472b6', '#c026d3', '#86198f'];

const fmtHours = (v: number) => `${Number(v).toLocaleString(undefined, { maximumFractionDigits: 1 })}h`;

export type TeamReportProps = { embedded?: boolean };

export const TeamReport: React.FC<TeamReportProps> = ({ embedded = false }) => {
  const [pods, setPods] = useState<PodBlock[]>([]);
  const [loading, setLoading] = useState(false);
  const [startDate, setStartDate] = useState<string>('');
  const [endDate, setEndDate] = useState<string>('');
  const [expandedPod, setExpandedPod] = useState<string | null>(null);

  useEffect(() => {
    const load = async () => {
      setLoading(true);
      try {
        const params = new URLSearchParams();
        if (startDate) params.append('start_date', startDate);
        if (endDate) params.append('end_date', endDate);
        const qs = params.toString();
        const res = await fetchWithAuth(`/api/team-report${qs ? `?${qs}` : ''}`);
        if (!res.ok) throw new Error('Failed');
        const js = await res.json();
        setPods(Array.isArray(js.data) ? js.data : []);
      } catch (err) {
        console.error(err);
        setPods([]);
      } finally {
        setLoading(false);
      }
    };
    load();
  }, [startDate, endDate]);

  const sortedPods = useMemo(
    () => [...pods].sort((a, b) => b.podTotalHours - a.podTotalHours),
    [pods]
  );

  const podBarData = useMemo(
    () =>
      sortedPods.map((p) => ({
        name: p.podName.length > 28 ? `${p.podName.slice(0, 26)}…` : p.podName,
        fullName: p.podName,
        hours: Number(p.podTotalHours) || 0,
        members: p.memberCount,
      })),
    [sortedPods]
  );

  const pieData = useMemo(
    () =>
      sortedPods.map((p) => ({
        name: p.podName,
        fullName: p.podName,
        value: Number(p.podTotalHours) || 0,
      })),
    [sortedPods]
  );

  const pieLegendData = useMemo(() => {
    const total = pieData.reduce((s, p) => s + p.value, 0);
    return pieData.map((p, i) => ({
      ...p,
      color: CHART_COLORS[i % CHART_COLORS.length],
      pct: total > 0 ? Math.round((p.value / total) * 100) : 0,
    }));
  }, [pieData]);

  const kpis = useMemo(() => {
    let totalHours = 0;
    let totalEntries = 0;
    const emails = new Set<string>();
    for (const p of pods) {
      totalHours += Number(p.podTotalHours) || 0;
      for (const m of p.members) {
        totalEntries += m.entries;
        emails.add((m.email || '').toLowerCase());
      }
    }
    return {
      totalHours,
      podCount: pods.length,
      uniqueMembers: emails.size,
      totalEntries,
    };
  }, [pods]);

  const topMembers = useMemo(() => {
    const rows: { name: string; email: string; hours: number; pod: string }[] = [];
    for (const p of pods) {
      for (const m of p.members) {
        rows.push({
          name: m.name || m.email,
          email: m.email,
          hours: Number(m.totalHours) || 0,
          pod: p.podName,
        });
      }
    }
    rows.sort((a, b) => b.hours - a.hours);
    return rows.slice(0, 12);
  }, [pods]);

  const memberBarData = useMemo(
    () =>
      topMembers.map((r) => ({
        label: r.name.length > 18 ? `${r.name.slice(0, 16)}…` : r.name,
        hours: r.hours,
      })),
    [topMembers]
  );

  return (
    <div>
      {!embedded && (
        <>
          <h2 className="text-2xl font-black mb-2">POD Resource Report</h2>
          <p className="text-sm text-gray-500 mb-6">
            Hours and activity counts from the daily tracker, grouped by POD and team member (respects your access level).
          </p>
        </>
      )}
      {embedded && (
        <p className="text-sm text-gray-600 mb-4">
          Hours and entries from the tracker for your POD scope; use the date range to narrow the period.
        </p>
      )}

      <div className="mb-6 grid grid-cols-1 md:grid-cols-2 gap-4 max-w-xl">
        <div>
          <label className="text-[11px] font-black text-gray-500 uppercase tracking-widest ml-1 mb-2 block">From</label>
          <input
            type="date"
            value={startDate}
            onChange={(e) => setStartDate(e.target.value)}
            className="w-full px-4 py-3 rounded-lg border border-gray-200"
          />
        </div>
        <div>
          <label className="text-[11px] font-black text-gray-500 uppercase tracking-widest ml-1 mb-2 block">To</label>
          <input
            type="date"
            value={endDate}
            onChange={(e) => setEndDate(e.target.value)}
            className="w-full px-4 py-3 rounded-lg border border-gray-200"
          />
        </div>
      </div>
      <p className="text-xs text-gray-400 mb-6">Leave both dates empty to view all available data.</p>

      {loading ? (
        <div className="text-gray-500">Loading…</div>
      ) : pods.length === 0 ? (
        <div className="text-gray-500 bg-white rounded-2xl p-8 border shadow-sm">No data for this range.</div>
      ) : (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-8">
            <div className="rounded-2xl border border-gray-100 bg-gradient-to-br from-purple-50 to-white p-4 shadow-sm">
              <div className="text-[11px] font-black text-gray-400 uppercase tracking-widest">Total hours</div>
              <div className="text-2xl font-black text-purple-800 tabular-nums">{fmtHours(kpis.totalHours)}</div>
            </div>
            <div className="rounded-2xl border border-gray-100 bg-white p-4 shadow-sm">
              <div className="text-[11px] font-black text-gray-400 uppercase tracking-widest">PODs</div>
              <div className="text-2xl font-black text-gray-900 tabular-nums">{kpis.podCount}</div>
            </div>
            <div className="rounded-2xl border border-gray-100 bg-white p-4 shadow-sm">
              <div className="text-[11px] font-black text-gray-400 uppercase tracking-widest">People</div>
              <div className="text-2xl font-black text-gray-900 tabular-nums">{kpis.uniqueMembers}</div>
            </div>
            <div className="rounded-2xl border border-gray-100 bg-white p-4 shadow-sm">
              <div className="text-[11px] font-black text-gray-400 uppercase tracking-widest">Entries</div>
              <div className="text-2xl font-black text-gray-900 tabular-nums">{kpis.totalEntries}</div>
            </div>
          </div>

          <div className="mb-8 grid grid-cols-1 xl:grid-cols-2 gap-6">
            <div className="bg-white rounded-2xl border shadow-sm p-4 md:p-6">
              <h3 className="text-sm font-black text-gray-800 mb-1">Hours by POD</h3>
              <p className="text-xs text-gray-500 mb-4">Tracked hours in the selected range</p>
              <div className="h-[min(360px,max(240px,28vh))] w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart layout="vertical" data={podBarData} margin={{ top: 4, right: 16, left: 4, bottom: 4 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#f3f4f6" horizontal={false} />
                    <XAxis type="number" tick={{ fontSize: 11 }} tickFormatter={(v) => `${v}h`} />
                    <YAxis type="category" dataKey="name" width={118} tick={{ fontSize: 10 }} interval={0} />
                    <Tooltip
                      formatter={(value: number) => [fmtHours(value), 'Hours']}
                      labelFormatter={(_, payload) => (payload?.[0]?.payload?.fullName as string) || ''}
                    />
                    <Bar dataKey="hours" radius={[0, 6, 6, 0]} maxBarSize={28}>
                      {podBarData.map((_, i) => (
                        <Cell key={`cell-${i}`} fill={CHART_COLORS[i % CHART_COLORS.length]} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="bg-white rounded-2xl border shadow-sm p-4 md:p-6">
              <h3 className="text-sm font-black text-gray-800 mb-1">Share of hours</h3>
              <p className="text-xs text-gray-500 mb-4">Distribution across PODs</p>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-center">
                <div className="h-[260px] w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart>
                      <Pie
                        data={pieData}
                        dataKey="value"
                        nameKey="name"
                        cx="50%"
                        cy="50%"
                        innerRadius={52}
                        outerRadius={88}
                        paddingAngle={2}
                        label={false}
                        labelLine={false}
                      >
                        {pieData.map((_, i) => (
                          <Cell key={`pie-${i}`} fill={CHART_COLORS[i % CHART_COLORS.length]} stroke="#fff" strokeWidth={1} />
                        ))}
                      </Pie>
                      <Tooltip
                        formatter={(value: number) => fmtHours(value)}
                        labelFormatter={(_, p) => (Array.isArray(p) && p[0] && (p[0] as { payload?: { fullName?: string } }).payload?.fullName) || ''}
                      />
                    </PieChart>
                  </ResponsiveContainer>
                </div>
                <div className="space-y-2 max-h-[260px] overflow-y-auto pr-1">
                  {pieLegendData.map((item) => (
                    <div key={item.fullName} className="flex items-center justify-between gap-2 text-xs">
                      <div className="flex items-center gap-2 min-w-0">
                        <span className="w-3 h-3 rounded-full shrink-0" style={{ backgroundColor: item.color }} />
                        <span className="text-gray-700 truncate">{item.fullName}</span>
                      </div>
                      <span className="font-black text-gray-900 tabular-nums">{item.pct}%</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>

          {topMembers.length > 0 && (
            <div className="mb-8 bg-white rounded-2xl border shadow-sm p-4 md:p-6">
              <h3 className="text-sm font-black text-gray-800 mb-1">Top contributors by hours</h3>
              <p className="text-xs text-gray-500 mb-4">Up to 12 people in this report range</p>
              <div className="h-[min(320px,40vh)] w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={memberBarData} margin={{ top: 8, right: 8, left: 4, bottom: 40 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#f3f4f6" vertical={false} />
                    <XAxis dataKey="label" tick={{ fontSize: 10 }} angle={-35} textAnchor="end" height={56} interval={0} />
                    <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => `${v}h`} />
                    <Tooltip formatter={(value: number) => [fmtHours(value), 'Hours']} />
                    <Bar dataKey="hours" fill="#9333ea" radius={[6, 6, 0, 0]} maxBarSize={36} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          )}

          <h3 className="text-lg font-black text-gray-900 mb-4">POD detail</h3>
          <div className="space-y-8">
            {sortedPods.map((pod) => (
              <div key={pod.podName} className="bg-white rounded-2xl shadow-sm border overflow-hidden">
                <button
                  type="button"
                  onClick={() => setExpandedPod((prev) => (prev === pod.podName ? null : pod.podName))}
                  className="w-full text-left"
                >
                  <div className="flex flex-wrap items-end justify-between gap-4 px-6 py-5 border-b border-gray-100 bg-gray-50/80">
                    <div>
                      <div className="text-[11px] font-black text-gray-400 uppercase tracking-widest">POD</div>
                      <div className="text-xl font-black text-gray-900">{pod.podName}</div>
                      <div className="text-xs text-gray-500 mt-1">
                        {pod.memberCount} team member{pod.memberCount === 1 ? '' : 's'}
                      </div>
                    </div>
                    <div className="text-right">
                      <div className="text-[11px] font-black text-gray-400 uppercase tracking-widest">POD total hours</div>
                      <div className="text-2xl font-black text-purple-700">{pod.podTotalHours}h</div>
                      <div className="text-xs text-gray-500 mt-1">{expandedPod === pod.podName ? 'Click to hide details' : 'Click to view details'}</div>
                    </div>
                  </div>
                </button>
                {expandedPod === pod.podName && (
                  <div>
                    <div className="overflow-x-auto">
                      <table className="w-full text-sm">
                        <thead>
                          <tr className="text-left text-[11px] font-black text-gray-400 uppercase tracking-widest border-b border-gray-100">
                            <th className="px-6 py-3">Name</th>
                            <th className="px-6 py-3">Email</th>
                            <th className="px-6 py-3 text-right">Entries</th>
                            <th className="px-6 py-3 text-right">Total hours</th>
                            <th className="px-6 py-3 text-right">Avg / entry</th>
                          </tr>
                        </thead>
                        <tbody>
                          {pod.members.map((m) => (
                            <tr key={`${pod.podName}-${m.email}`} className="border-b border-gray-50 last:border-0 hover:bg-gray-50/50">
                              <td className="px-6 py-3 font-bold text-gray-900">{m.name}</td>
                              <td className="px-6 py-3 text-gray-500">{m.email}</td>
                              <td className="px-6 py-3 text-right tabular-nums">{m.entries}</td>
                              <td className="px-6 py-3 text-right font-black tabular-nums">{m.totalHours}h</td>
                              <td className="px-6 py-3 text-right text-gray-600 tabular-nums">{m.avgHoursPerEntry}h</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
};

export default TeamReport;
