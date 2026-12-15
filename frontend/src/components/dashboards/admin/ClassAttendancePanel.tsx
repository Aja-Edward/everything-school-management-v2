/**
 * One class's attendance register, for school and section admins.
 *
 * Shows whether the teacher actually marked the register: each pupil's
 * counts, each school day's morning (and afternoon, for twice-a-day schools)
 * register with who marked it, and the school days nobody did. Data comes
 * from GET /api/attendance/attendance/class-overview/.
 */
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertCircle, AlertTriangle, CalendarDays, CheckCircle2, Loader2, RefreshCw, Search, XCircle,
} from 'lucide-react';
import {
  Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts';
import {
  getClassAttendanceOverview,
  type ClassAttendanceDay,
  type ClassAttendanceOverview,
} from '@/services/AttendanceService';

// Categorical slots 1 and 2 of the validated chart palette.
const PRESENT_COLOR = '#257de0';
const ABSENT_COLOR = '#f47230';

const SESSION_LABEL: Record<string, string> = { morning: 'Morning', afternoon: 'Afternoon' };

const fmtDate = (iso: string, opts: Intl.DateTimeFormatOptions = { day: 'numeric', month: 'short' }) =>
  new Date(`${iso}T00:00:00`).toLocaleDateString('en-GB', opts);

const rateText = (rate: number | null) => (rate === null ? '—' : `${rate}%`);

/** The register that counts for the day: morning, else whichever was taken. */
const mainRegister = (day: ClassAttendanceDay) =>
  day.sessions.morning?.taken
    ? day.sessions.morning
    : Object.values(day.sessions).find((s) => s.taken);

interface Props {
  classroomId: number;
}

const ClassAttendancePanel: React.FC<Props> = ({ classroomId }) => {
  const [data, setData] = useState<ClassAttendanceOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [termId, setTermId] = useState<number | ''>('');
  const [start, setStart] = useState('');
  const [end, setEnd] = useState('');
  const [search, setSearch] = useState('');
  const [onlyMissed, setOnlyMissed] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await getClassAttendanceOverview({
        classroom: classroomId,
        ...(termId !== '' ? { term: termId } : {}),
        ...(start ? { start } : {}),
        ...(end ? { end } : {}),
      });
      setData(result);
      if (termId === '' && result.term) setTermId(result.term.id);
    } catch (err: any) {
      setError(err?.response?.data?.detail || err?.message || 'Failed to load attendance');
    } finally {
      setLoading(false);
    }
  }, [classroomId, termId, start, end]);

  useEffect(() => {
    load();
  }, [load]);

  const changeTerm = (value: string) => {
    setStart('');
    setEnd('');
    setTermId(value === '' ? '' : Number(value));
  };

  const pupils = useMemo(
    () =>
      (data?.pupils ?? []).filter(
        (p) =>
          p.name.toLowerCase().includes(search.toLowerCase()) ||
          p.registration_number.toLowerCase().includes(search.toLowerCase()),
      ),
    [data, search],
  );

  const days = useMemo(() => {
    const all = [...(data?.days ?? [])].reverse(); // newest first
    return onlyMissed
      ? all.filter((d) => d.is_school_day && Object.values(d.sessions).some((s) => !s.taken))
      : all;
  }, [data, onlyMissed]);

  const chartData = useMemo(
    () =>
      (data?.days ?? [])
        .filter((d) => d.is_school_day || Object.values(d.sessions).some((s) => s.taken))
        .map((d) => {
          const reg = mainRegister(d);
          return {
            date: d.date,
            label: fmtDate(d.date),
            present: reg ? reg.present + reg.late : 0,
            absent: reg ? reg.absent + reg.excused : 0,
            taken: Boolean(reg),
          };
        }),
    [data],
  );

  if (loading && !data) {
    return (
      <div className="flex items-center justify-center py-20 text-gray-300">
        <Loader2 size={28} className="animate-spin" />
      </div>
    );
  }

  if (error && !data) {
    return (
      <div className="bg-white rounded-2xl border border-gray-100 p-8 text-center">
        <AlertCircle size={28} className="text-red-400 mx-auto mb-3" />
        <p className="text-sm font-bold text-gray-700 mb-1">Couldn't load attendance</p>
        <p className="text-sm text-gray-400 mb-4">{error}</p>
        <button
          onClick={load}
          className="px-5 py-2 rounded-xl bg-primary-600 text-white text-sm font-bold hover:bg-primary-700"
        >
          Try again
        </button>
      </div>
    );
  }

  if (!data) return null;
  const { summary, sessions } = data;

  return (
    <div className="space-y-6">
      {/* ── Filters ── */}
      <div className="bg-white rounded-2xl border border-gray-100 shadow-sm p-4 flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1 text-[10px] font-bold tracking-[0.14em] uppercase text-gray-400">
          Term
          <select
            value={termId}
            onChange={(e) => changeTerm(e.target.value)}
            className="min-w-[220px] px-3 py-2 rounded-xl border border-gray-200 text-sm font-semibold text-gray-800 normal-case tracking-normal bg-white"
          >
            {data.terms.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
                {t.is_current ? ' (current)' : ''}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-[10px] font-bold tracking-[0.14em] uppercase text-gray-400">
          From
          <input
            type="date"
            value={start || data.start}
            onChange={(e) => setStart(e.target.value)}
            className="px-3 py-2 rounded-xl border border-gray-200 text-sm font-semibold text-gray-800"
          />
        </label>
        <label className="flex flex-col gap-1 text-[10px] font-bold tracking-[0.14em] uppercase text-gray-400">
          To
          <input
            type="date"
            value={end || data.end}
            onChange={(e) => setEnd(e.target.value)}
            className="px-3 py-2 rounded-xl border border-gray-200 text-sm font-semibold text-gray-800"
          />
        </label>
        {(start || end) && (
          <button
            onClick={() => { setStart(''); setEnd(''); }}
            className="px-3 py-2 rounded-xl text-sm font-bold text-gray-500 hover:text-gray-900"
          >
            Whole term
          </button>
        )}
        <button
          onClick={load}
          className="ml-auto flex items-center gap-2 px-4 py-2 rounded-xl bg-white border border-gray-200 text-sm font-bold text-gray-500 hover:text-gray-900 hover:border-gray-300"
        >
          <RefreshCw size={14} className={loading ? 'animate-spin' : ''} /> Refresh
        </button>
      </div>

      {/* ── No registers at all ── */}
      {!data.has_registers && (
        <div className="bg-amber-50 border border-amber-200 rounded-2xl p-5 flex items-start gap-3">
          <AlertTriangle size={20} className="text-amber-500 flex-shrink-0 mt-0.5" />
          <div>
            <p className="text-sm font-bold text-amber-800">No registers taken</p>
            <p className="text-sm text-amber-700">
              Nobody has marked attendance for this class between {fmtDate(data.start, { day: 'numeric', month: 'long', year: 'numeric' })} and{' '}
              {fmtDate(data.end, { day: 'numeric', month: 'long', year: 'numeric' })}. If the school typed attendance onto the
              report cards instead, those figures are kept on the reports, not here.
            </p>
          </div>
        </div>
      )}

      {/* ── Stat tiles ── */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        {[
          { label: 'School days', value: summary.school_days, note: `${fmtDate(data.start)} – ${fmtDate(data.end)}` },
          {
            label: 'Registers taken',
            value: `${summary.registers_taken} / ${summary.registers_expected}`,
            note: data.registers_per_day === 2 ? 'Morning and afternoon' : 'One a day',
          },
          {
            label: 'Days never marked',
            value: summary.days_never_marked,
            note: summary.days_never_marked ? 'No register at all' : 'Every school day marked',
            warn: summary.days_never_marked > 0,
          },
          { label: 'Attendance rate', value: rateText(summary.attendance_rate), note: 'Present or late, of marks' },
        ].map((tile) => (
          <div key={tile.label} className="bg-white rounded-2xl border border-gray-100 shadow-sm px-4 py-4">
            <p className="text-[10px] font-bold tracking-[0.16em] uppercase text-gray-400 mb-1.5">{tile.label}</p>
            <p className="text-2xl font-bold text-gray-900 leading-none flex items-center gap-2">
              {tile.warn && <AlertTriangle size={18} className="text-red-500" aria-label="warning" />}
              {tile.value}
            </p>
            <p className="text-xs text-gray-400 mt-1.5">{tile.note}</p>
          </div>
        ))}
      </div>

      {/* ── Daily chart ── */}
      {data.has_registers && chartData.length > 0 && (
        <div className="bg-white rounded-2xl border border-gray-100 shadow-sm p-5">
          <p className="text-sm font-bold text-gray-800">Pupils present each day</p>
          <p className="text-xs text-gray-400 mb-4">
            From the morning register (the afternoon when no morning register was taken). An empty day had no register.
          </p>
          <div style={{ width: '100%', height: 240 }}>
            <ResponsiveContainer>
              <BarChart data={chartData} margin={{ top: 4, right: 8, left: -16, bottom: 0 }} barCategoryGap={2}>
                <CartesianGrid vertical={false} stroke="#eeeeee" />
                <XAxis dataKey="label" tick={{ fontSize: 11, fill: '#666666' }} tickLine={false} axisLine={{ stroke: '#dddddd' }} minTickGap={16} />
                <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#666666' }} tickLine={false} axisLine={false} />
                <Tooltip
                  cursor={{ fill: 'rgba(0,0,0,0.04)' }}
                  content={({ active, payload }) => {
                    if (!active || !payload?.length) return null;
                    const d = payload[0].payload as (typeof chartData)[number];
                    return (
                      <div className="bg-white border border-gray-200 rounded-xl shadow-lg px-3 py-2 text-xs text-gray-700">
                        <p className="font-bold text-gray-900 mb-1">{fmtDate(d.date, { weekday: 'short', day: 'numeric', month: 'short' })}</p>
                        {d.taken ? (
                          <>
                            <p><span className="inline-block w-2 h-2 rounded-sm mr-1.5" style={{ background: PRESENT_COLOR }} />Present or late: {d.present}</p>
                            <p><span className="inline-block w-2 h-2 rounded-sm mr-1.5" style={{ background: ABSENT_COLOR }} />Absent or excused: {d.absent}</p>
                          </>
                        ) : (
                          <p className="text-red-600 font-semibold">No register taken</p>
                        )}
                      </div>
                    );
                  }}
                />
                <Legend iconType="square" iconSize={8} wrapperStyle={{ fontSize: 12, color: '#666666' }} />
                <Bar dataKey="present" name="Present or late" stackId="a" fill={PRESENT_COLOR} stroke="#ffffff" strokeWidth={1} />
                <Bar dataKey="absent" name="Absent or excused" stackId="a" fill={ABSENT_COLOR} stroke="#ffffff" strokeWidth={1} radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 xl:grid-cols-5 gap-6">
        {/* ── Per pupil ── */}
        <div className="xl:col-span-3 bg-white rounded-2xl border border-gray-100 shadow-sm overflow-hidden">
          <div className="px-5 py-4 border-b border-gray-100 flex items-center justify-between gap-3 flex-wrap">
            <p className="text-sm font-bold text-gray-800">Pupils ({summary.pupils})</p>
            <div className="relative">
              <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-300" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search pupils"
                className="pl-8 pr-3 py-2 rounded-xl border border-gray-200 text-sm w-52"
              />
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-[10px] font-bold tracking-[0.12em] uppercase text-gray-400 bg-gray-50">
                  <th className="text-left px-5 py-2.5">Pupil</th>
                  <th className="text-right px-3 py-2.5">Present</th>
                  <th className="text-right px-3 py-2.5">Absent</th>
                  <th className="text-right px-3 py-2.5">Late</th>
                  <th className="text-right px-3 py-2.5">Excused</th>
                  <th className="text-right px-3 py-2.5">Marked</th>
                  <th className="text-right px-5 py-2.5">Rate</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-50">
                {pupils.map((p) => (
                  <tr key={p.id} className="hover:bg-gray-50/60">
                    <td className="px-5 py-2.5">
                      <p className="font-semibold text-gray-800">{p.name}</p>
                      <p className="text-xs text-gray-400">
                        {p.registration_number}
                        {!p.enrolled && ' · no longer in this class'}
                      </p>
                    </td>
                    <td className="text-right px-3 tabular-nums">{p.present}</td>
                    <td className="text-right px-3 tabular-nums">{p.absent}</td>
                    <td className="text-right px-3 tabular-nums">{p.late}</td>
                    <td className="text-right px-3 tabular-nums">{p.excused}</td>
                    <td className="text-right px-3 tabular-nums text-gray-500">{p.marked}</td>
                    <td className="text-right px-5 tabular-nums font-bold text-gray-900">{rateText(p.rate)}</td>
                  </tr>
                ))}
                {pupils.length === 0 && (
                  <tr>
                    <td colSpan={7} className="px-5 py-8 text-center text-sm text-gray-400">No pupils found.</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          <p className="px-5 py-3 text-xs text-gray-400 border-t border-gray-100">
            Rate is present or late over the registers the pupil was marked on. The report card's Times Present is counted from school days.
          </p>
        </div>

        {/* ── By date ── */}
        <div className="xl:col-span-2 bg-white rounded-2xl border border-gray-100 shadow-sm overflow-hidden">
          <div className="px-5 py-4 border-b border-gray-100 flex items-center justify-between gap-3">
            <p className="text-sm font-bold text-gray-800 flex items-center gap-2">
              <CalendarDays size={15} className="text-gray-400" /> Registers by day
            </p>
            <label className="flex items-center gap-2 text-xs font-semibold text-gray-500">
              <input type="checkbox" checked={onlyMissed} onChange={(e) => setOnlyMissed(e.target.checked)} />
              Only missed
            </label>
          </div>
          <div className="max-h-[560px] overflow-y-auto divide-y divide-gray-50">
            {days.map((d) => (
              <div key={d.date} className="px-5 py-3">
                <p className="text-xs font-bold text-gray-700 mb-1.5">
                  {fmtDate(d.date, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' })}
                  {!d.is_school_day && <span className="ml-2 font-semibold text-gray-400">(not a school day)</span>}
                </p>
                <div className="space-y-1">
                  {sessions.map((session) => {
                    const reg = d.sessions[session];
                    return (
                      <div key={session} className="flex items-start gap-2 text-xs">
                        {reg?.taken ? (
                          <CheckCircle2 size={14} className="text-emerald-600 flex-shrink-0 mt-px" aria-label="taken" />
                        ) : (
                          <XCircle size={14} className="text-red-500 flex-shrink-0 mt-px" aria-label="not taken" />
                        )}
                        <span className="w-16 flex-shrink-0 font-semibold text-gray-500">{SESSION_LABEL[session] ?? session}</span>
                        {reg?.taken ? (
                          <span className="text-gray-600">
                            {reg.marked}/{summary.pupils} marked · {reg.present + reg.late} present
                            {reg.absent ? ` · ${reg.absent} absent` : ''}
                            <span className="block text-gray-400">by {reg.marked_by.join(', ')}</span>
                          </span>
                        ) : (
                          <span className="font-semibold text-red-600">Not marked</span>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            ))}
            {days.length === 0 && (
              <p className="px-5 py-8 text-center text-sm text-gray-400">
                {onlyMissed ? 'Every register in this range was taken.' : 'No school days in this range.'}
              </p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

export default ClassAttendancePanel;
