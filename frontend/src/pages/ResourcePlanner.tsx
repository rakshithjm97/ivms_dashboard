import React, { useState, useEffect } from 'react';
import SearchableSelect from '../components/SearchableSelect';
import { fetchWithAuth } from '../utils/api';

const ResourcePlanner: React.FC<any> = ({ currentUser }) => {
  const [filterOptions, setFilterOptions] = useState<any>({
    products: [],
    projectNames: [],
    natureOfWork: [],
    tasks: [],
    podNames: [],
  });
  const [filtersLoading, setFiltersLoading] = useState(true);

  const [date, setDate] = useState<string>(new Date().toISOString().split('T')[0]);
  const [podName, setPodName] = useState('');
  const [product, setProduct] = useState('');
  const [projectName, setProjectName] = useState('');
  const [mode, setMode] = useState('');
  const [nature, setNature] = useState('');
  const [task, setTask] = useState('');
  const [loading, setLoading] = useState(false);
  const [copyLoading, setCopyLoading] = useState(false);
  const [replaceOnCopy, setReplaceOnCopy] = useState(false);
  const [msg, setMsg] = useState('');
  const [aiSuggestions, setAiSuggestions] = useState<any>({ combos: [], topProjects: [], topTasks: [], topNatureOfWork: [] });
  const [aiLoading, setAiLoading] = useState(false);

  // Fetch filter options on mount
  useEffect(() => {
    const loadFilters = async () => {
      try {
        const res = await fetchWithAuth('/api/daily_activity/filters');
        if (res.ok) {
          const data = await res.json();
          setFilterOptions({
            products: data.products || [],
            projectNames: data.projectNames || [],
            natureOfWork: data.natureOfWork || [],
            tasks: data.tasks || [],
            podNames: data.podNames || []
          });
        }
      } catch (err) {
        console.error('Failed to load filter options:', err);
      } finally {
        setFiltersLoading(false);
      }
    };
    loadFilters();
  }, []);

  useEffect(() => {
    const loadSuggestions = async () => {
      setAiLoading(true);
      try {
        const qs = new URLSearchParams();
        qs.set('window_days', '14');
        if (product) qs.set('product', product);
        const res = await fetchWithAuth(`/api/ai/autofill-suggestions?${qs.toString()}`);
        if (res.ok) {
          const j = await res.json();
          setAiSuggestions(j.data || { combos: [], topProjects: [], topTasks: [], topNatureOfWork: [] });
        }
      } catch (e) {
        // ignore
      } finally {
        setAiLoading(false);
      }
    };
    loadSuggestions();
  }, [product]);

  const submitPlan = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setMsg('');
    try {
      const payload = { date, podName, product, projectName, modeOfFunctioning: mode, natureOfWork: nature, task };
      const res = await fetchWithAuth('/api/resource', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
      if (!res.ok) throw new Error('Failed to save plan');
      setMsg('✓ Plan committed successfully');
      // Reset form
      setDate(new Date().toISOString().split('T')[0]);
      setPodName('');
      setProduct('');
      setProjectName('');
      setMode('');
      setNature('');
      setTask('');
    } catch (err: any) {
      setMsg(`✗ ${err?.message || 'Error submitting plan'}`);
    } finally { setLoading(false); }
  };

  /** Previous calendar day for a YYYY-MM-DD string (local date, matches date picker). */
  const previousCalendarDay = (isoYmd: string) => {
    const [y, m, day] = isoYmd.split('-').map(Number);
    const d = new Date(y, m - 1, day);
    d.setDate(d.getDate() - 1);
    const yy = d.getFullYear();
    const mm = String(d.getMonth() + 1).padStart(2, '0');
    const dd = String(d.getDate()).padStart(2, '0');
    return `${yy}-${mm}-${dd}`;
  };

  const copyFromPreviousDay = async () => {
    const fromDate = previousCalendarDay(date);
    setCopyLoading(true);
    setMsg('');
    try {
      const res = await fetchWithAuth('/api/resource/copy-day', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ fromDate, toDate: date, replace: replaceOnCopy }),
      });
      const j = await res.json().catch(() => ({}));
      if (!res.ok) {
        setMsg(`✗ ${j.message || res.statusText || 'Copy failed'}`);
        return;
      }
      setMsg(`✓ Copied ${j.copied ?? 0} row(s) from ${fromDate} → ${date}${replaceOnCopy ? ' (replaced existing for this date)' : ''}`);
    } catch (err: any) {
      setMsg(`✗ ${err?.message || 'Copy failed'}`);
    } finally {
      setCopyLoading(false);
    }
  };

  return (
    <div>
      <h2 className="text-2xl font-black mb-6">Daily Plan</h2>
      <form onSubmit={submitPlan} className="bg-white rounded-2xl p-8 shadow-sm border">
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div>
            <label className="text-[11px] font-black text-gray-500">Date</label>
            <input type="date" value={date} onChange={e=>setDate(e.target.value)} className="w-full px-4 py-3 rounded-lg border" />
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={copyLoading}
                onClick={copyFromPreviousDay}
                className="text-xs font-bold px-3 py-2 rounded-lg border border-purple-200 bg-purple-50 text-purple-800 hover:bg-purple-100 disabled:opacity-50"
              >
                {copyLoading ? 'Copying…' : `Copy all rows from ${previousCalendarDay(date)}`}
              </button>
              <label className="text-xs text-gray-600 flex items-center gap-1 cursor-pointer">
                <input
                  type="checkbox"
                  checked={replaceOnCopy}
                  onChange={e => setReplaceOnCopy(e.target.checked)}
                />
                Replace plans already on this date
              </label>
            </div>
          </div>
          <SearchableSelect label="POD Name" placeholder="Select POD" value={podName} onChange={(v)=>setPodName(v)} options={filterOptions.podNames} />
          <SearchableSelect label="Mode of Functioning" placeholder="Select mode" value={mode} onChange={(v)=>setMode(v)} options={['WFO', 'WFH']} />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mt-4">
          <SearchableSelect label="Product" placeholder="Select product" value={product} onChange={(v)=>setProduct(v)} options={filterOptions.products} />
          <SearchableSelect label="Project Name" placeholder="Select project" value={projectName} onChange={(v)=>setProjectName(v)} options={filterOptions.projectNames} />
        </div>

        <div className="mt-4 rounded-lg border border-indigo-100 bg-indigo-50 p-3">
          <div className="text-xs font-black text-indigo-700 mb-2">Smart Auto-Fill Assistant (last 14 days)</div>
          {aiLoading ? (
            <div className="text-xs text-indigo-500">Loading suggestions...</div>
          ) : aiSuggestions.combos?.length ? (
            <div className="flex flex-wrap gap-2">
              {aiSuggestions.combos.slice(0, 4).map((c: any, idx: number) => (
                <button
                  key={`planner-combo-${idx}`}
                  type="button"
                  onClick={() => {
                    if (c.projectName) setProjectName(c.projectName);
                    if (c.task) setTask(c.task);
                    if (c.natureOfWork) setNature(c.natureOfWork);
                  }}
                  className="px-2 py-1 rounded-md text-xs bg-white text-indigo-700 border border-indigo-200 hover:bg-indigo-100"
                >
                  {c.projectName || '-'} / {c.task || '-'} / {c.natureOfWork || '-'}
                </button>
              ))}
            </div>
          ) : (
            <div className="text-xs text-indigo-500">No recent patterns yet.</div>
          )}
        </div>

        <div className="mt-4">
          <SearchableSelect label="Nature of Work" placeholder="Nature of work" value={nature} onChange={(v)=>setNature(v)} options={filterOptions.natureOfWork} />
        </div>

        <div className="mt-4">
          <SearchableSelect label="Task" placeholder="Select task" value={task} onChange={(v)=>setTask(v)} options={filterOptions.tasks} />
        </div>

        {msg && <div className="mt-4 text-sm text-gray-700">{msg}</div>}
        <button disabled={loading} className="mt-6 w-full px-6 py-3 rounded-xl bg-purple-600 text-white font-black">{loading? 'Committing...':'COMMIT PLAN'}</button>
      </form>
    </div>
  );
};

export default ResourcePlanner;
