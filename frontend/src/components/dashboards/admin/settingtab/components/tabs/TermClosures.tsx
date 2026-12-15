import React, { useEffect, useState } from 'react';
import { CalendarOff, Loader2, Plus, Trash2, X } from 'lucide-react';
import { toast } from 'react-hot-toast';
import api from '@/services/api';

/**
 * Mid-term break, public holidays and other holidays for one term.
 * Report cards leave these days out of "Times School Opened"; a term with
 * none set has nothing left out.
 */

type ClosureKind = 'mid_term_break' | 'public_holiday' | 'holiday';

interface Closure {
  id: number;
  kind: ClosureKind;
  kind_name: string;
  title: string;
  term: number;
  start_date: string;
  end_date: string;
}

const KINDS: { value: ClosureKind; label: string }[] = [
  { value: 'mid_term_break', label: 'Mid-term break' },
  { value: 'public_holiday', label: 'Public holiday' },
  { value: 'holiday', label: 'Other holiday' },
];

const ENDPOINT = '/api/academics/closures/';

const formatDay = (iso: string) =>
  new Date(`${iso}T00:00:00`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });

/** Weekdays from start to end: the school days a closure takes off. */
const weekdays = (start: string, end: string) => {
  let n = 0;
  const day = new Date(`${start}T00:00:00`);
  const last = new Date(`${end}T00:00:00`);
  while (day <= last) {
    if (day.getDay() !== 0 && day.getDay() !== 6) n += 1;
    day.setDate(day.getDate() + 1);
  }
  return n;
};

const errorText = (error: any) => {
  const data = error?.response?.data;
  if (data && typeof data === 'object') {
    const first = Object.values(data)[0];
    if (Array.isArray(first) && first.length) return String(first[0]);
    if (first) return String(first);
  }
  return error?.message || 'Something went wrong';
};

interface Props {
  termId: string | number;
  termStart: string;
  termEnd: string;
}

const emptyForm = { kind: 'mid_term_break' as ClosureKind, title: '', start_date: '', end_date: '' };

const TermClosures: React.FC<Props> = ({ termId, termStart, termEnd }) => {
  const [closures, setClosures] = useState<Closure[]>([]);
  const [loading, setLoading] = useState(true);
  const [adding, setAdding] = useState(false);
  const [saving, setSaving] = useState(false);
  const [form, setForm] = useState(emptyForm);

  const load = async () => {
    try {
      const data = await api.get(ENDPOINT, { term: termId });
      setClosures(Array.isArray(data) ? data : data?.results || []);
    } catch (error) {
      console.error('Failed to load holidays', error);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [termId]);

  const save = async () => {
    if (!form.start_date) {
      toast.error('Pick the first day');
      return;
    }
    setSaving(true);
    try {
      await api.post(ENDPOINT, {
        kind: form.kind,
        title: form.title.trim() || KINDS.find((k) => k.value === form.kind)!.label,
        term: termId,
        start_date: form.start_date,
        end_date: form.end_date || null,
      });
      toast.success('Holiday added');
      setForm(emptyForm);
      setAdding(false);
      await load();
    } catch (error) {
      toast.error(errorText(error));
    } finally {
      setSaving(false);
    }
  };

  const remove = async (closure: Closure) => {
    if (!window.confirm(`Remove "${closure.title}"? Its days will count as school days again.`)) return;
    try {
      await api.delete(`${ENDPOINT}${closure.id}/`);
      setClosures((list) => list.filter((c) => c.id !== closure.id));
      toast.success('Holiday removed');
    } catch (error) {
      toast.error(errorText(error));
    }
  };

  const daysOff = closures.reduce((n, c) => n + weekdays(c.start_date, c.end_date), 0);
  const inputCls =
    'w-full px-2.5 py-1.5 text-xs border border-gray-300 rounded-md focus:outline-none focus:ring-1 focus:ring-black';

  return (
    <div className="mt-3 rounded-lg border border-gray-200 bg-white" data-testid={`term-closures-${termId}`}>
      <div className="flex items-center justify-between px-3 py-2 border-b border-gray-100">
        <p className="text-xs font-semibold text-gray-700 flex items-center gap-1.5">
          <CalendarOff className="w-3.5 h-3.5" />
          Holidays &amp; breaks
          {closures.length > 0 && (
            <span className="font-normal text-gray-500">
              · {daysOff} school day{daysOff === 1 ? '' : 's'} not counted on report cards
            </span>
          )}
        </p>
        {!adding && (
          <button
            onClick={() => setAdding(true)}
            className="inline-flex items-center gap-1 px-2 py-1 text-xs font-semibold text-gray-700 hover:bg-gray-100 rounded-md"
          >
            <Plus className="w-3.5 h-3.5" /> Add
          </button>
        )}
      </div>

      {loading ? (
        <div className="px-3 py-2 text-xs text-gray-400 flex items-center gap-1.5">
          <Loader2 className="w-3 h-3 animate-spin" /> Loading…
        </div>
      ) : closures.length === 0 && !adding ? (
        <p className="px-3 py-2 text-xs text-gray-400">
          None set. Every weekday of the term counts as a school day.
        </p>
      ) : (
        <ul className="divide-y divide-gray-100">
          {closures.map((c) => (
            <li key={c.id} className="flex items-center justify-between gap-2 px-3 py-2">
              <div className="min-w-0">
                <p className="text-xs font-medium text-gray-900 truncate">
                  {c.title} <span className="font-normal text-gray-500">· {c.kind_name}</span>
                </p>
                <p className="text-xs text-gray-500">
                  {c.start_date === c.end_date
                    ? formatDay(c.start_date)
                    : `${formatDay(c.start_date)} – ${formatDay(c.end_date)}`}
                  {' · '}
                  {weekdays(c.start_date, c.end_date)} school day{weekdays(c.start_date, c.end_date) === 1 ? '' : 's'}
                </p>
              </div>
              <button
                onClick={() => remove(c)}
                className="p-1.5 text-gray-400 hover:text-gray-900 hover:bg-gray-100 rounded-md"
                title="Remove"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </button>
            </li>
          ))}
        </ul>
      )}

      {adding && (
        <div className="px-3 py-3 border-t border-gray-100 space-y-2 bg-gray-50">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <select
              value={form.kind}
              onChange={(e) => setForm({ ...form, kind: e.target.value as ClosureKind })}
              className={inputCls}
              aria-label="Kind of holiday"
            >
              {KINDS.map((k) => (
                <option key={k.value} value={k.value}>{k.label}</option>
              ))}
            </select>
            <input
              type="text"
              value={form.title}
              onChange={(e) => setForm({ ...form, title: e.target.value })}
              placeholder="Name (e.g. Independence Day)"
              className={inputCls}
              aria-label="Name"
            />
            <label className="text-xs text-gray-600">
              First day
              <input
                type="date"
                min={termStart}
                max={termEnd}
                value={form.start_date}
                onChange={(e) => setForm({ ...form, start_date: e.target.value })}
                className={inputCls}
              />
            </label>
            <label className="text-xs text-gray-600">
              Last day <span className="text-gray-400">(blank for one day)</span>
              <input
                type="date"
                min={form.start_date || termStart}
                max={termEnd}
                value={form.end_date}
                onChange={(e) => setForm({ ...form, end_date: e.target.value })}
                className={inputCls}
              />
            </label>
          </div>
          <div className="flex justify-end gap-2">
            <button
              onClick={() => { setAdding(false); setForm(emptyForm); }}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-semibold text-gray-600 hover:bg-gray-200 rounded-md"
            >
              <X className="w-3.5 h-3.5" /> Cancel
            </button>
            <button
              onClick={save}
              disabled={saving}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-semibold bg-primary-600 text-white rounded-md hover:bg-primary-700 disabled:opacity-50"
            >
              {saving && <Loader2 className="w-3.5 h-3.5 animate-spin" />} Save holiday
            </button>
          </div>
        </div>
      )}
    </div>
  );
};

export default TermClosures;
