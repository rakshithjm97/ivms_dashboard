import React, { useEffect, useState } from 'react';
import { Bell } from 'lucide-react';
import { fetchWithAuth } from '../utils/api';

const NotificationBell: React.FC = () => {
  const [open, setOpen] = useState(false);
  const [count, setCount] = useState(0);
  const [items, setItems] = useState<any[]>([]);

  const load = async () => {
    try {
      const [c, f] = await Promise.all([
        fetchWithAuth('/api/notifications/unread-count'),
        fetchWithAuth('/api/notifications/feed?limit=20'),
      ]);
      if (c.ok) {
        const j = await c.json();
        setCount(j.count || 0);
      }
      if (f.ok) {
        const j = await f.json();
        setItems(Array.isArray(j.data) ? j.data : []);
      }
    } catch (e) {
      // ignore
    }
  };

  useEffect(() => {
    load();
    const id = window.setInterval(load, 45000);
    return () => window.clearInterval(id);
  }, []);

  const markRead = async (id: string) => {
    await fetchWithAuth(`/api/notifications/${id}/read`, { method: 'POST' });
    await load();
  };

  const markAllRead = async () => {
    await fetchWithAuth('/api/notifications/mark-all-read', { method: 'POST' });
    await load();
  };

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setOpen((s) => !s)}
        className="relative p-2 rounded-xl border border-gray-200 hover:bg-gray-50"
      >
        <Bell size={18} />
        {count > 0 && (
          <span className="absolute -top-1 -right-1 min-w-[18px] h-[18px] px-1 rounded-full bg-red-500 text-white text-[10px] font-black flex items-center justify-center">
            {count > 99 ? '99+' : count}
          </span>
        )}
      </button>
      {open && (
        <div className="absolute right-0 mt-2 w-96 max-h-[480px] overflow-auto rounded-xl border bg-white shadow-xl z-40">
          <div className="flex items-center justify-between px-4 py-3 border-b">
            <div className="font-black text-sm">Notifications</div>
            <button onClick={markAllRead} className="text-xs text-purple-600 font-bold">Mark all read</button>
          </div>
          {items.length === 0 ? (
            <div className="p-4 text-sm text-gray-500">No notifications yet.</div>
          ) : (
            <div className="divide-y">
              {items.map((n) => (
                <button
                  key={n.id}
                  onClick={() => markRead(n.id)}
                  className={`w-full text-left px-4 py-3 hover:bg-gray-50 ${n.isRead ? 'opacity-60' : ''}`}
                >
                  <div className="text-sm font-bold">{n.title}</div>
                  <div className="text-xs text-gray-600 mt-1">{n.message}</div>
                  <div className="text-[10px] text-gray-400 mt-1">{(n.createdAt || '').replace('T', ' ').slice(0, 16)}</div>
                </button>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
};

export default NotificationBell;
