import React, { useEffect, useMemo, useState } from 'react';
import { Download, RotateCcw, Save } from 'lucide-react';
import { toast } from 'react-hot-toast';
import tenantService, { ReportCardSettings as RCSettings } from '@/services/TenantService';
import resultService, { EducationLevelType } from '@/services/ResultService';

/**
 * Settings › Exams & Results › Report Card.
 *
 * A school's own wording on its printed term reports, and the details and
 * columns it leaves off. Only what the school changes is saved; a blank box
 * prints the report's usual wording. Must match the keys in the backend's
 * result/report_card.py.
 */

type Field = { key: string; label: string; hideable?: boolean; note?: string };

const HEADER: Field[] = [
  { key: 'name', label: 'NAME' },
  { key: 'adm_no', label: 'ADM NO', hideable: true },
  { key: 'age', label: 'AGE', hideable: true },
  { key: 'class', label: 'CLASS' },
  { key: 'section', label: 'SECTION', hideable: true, note: 'The sub-division of a class, e.g. "Arm"' },
  { key: 'stream', label: 'STREAM', hideable: true, note: 'Senior Secondary only' },
  { key: 'no_in_class', label: 'NO. IN CLASS', hideable: true },
  { key: 'position', label: 'POSITION', note: 'Shown or hidden by "Show position on result"' },
  { key: 'next_term', label: 'NEXT TERM', hideable: true },
];

const COLUMNS: Field[] = [
  { key: 'col_subject', label: 'SUBJECT' },
  { key: 'col_ca_group', label: 'CONTINUOUS ASSESSMENT' },
  { key: 'col_ca', label: 'CA', hideable: true, note: 'CA total' },
  { key: 'col_total', label: 'TOTAL', hideable: true },
  { key: 'col_max', label: 'MAX', note: 'Shown or hidden by "Class Max / Min per Subject"' },
  { key: 'col_min', label: 'MIN', note: 'Shown or hidden by "Class Max / Min per Subject"' },
  { key: 'col_position', label: 'POS', hideable: true },
  { key: 'col_grade', label: 'GRD', hideable: true },
  { key: 'col_remark', label: 'REMARK', hideable: true },
];

const TITLES: Field[] = [
  { key: 'report_title_nursery', label: 'Nursery Termly Report', note: 'Nursery report title' },
  { key: 'report_title_primary', label: 'Primary School Termly Report', note: 'Primary report title' },
  { key: 'report_title_junior_secondary', label: 'Junior Secondary School Termly Report', note: 'Junior Secondary report title' },
  { key: 'report_title_senior_secondary', label: 'Senior Secondary School Termly Report', note: 'Senior Secondary report title' },
  { key: 'academic_performance', label: 'Academic Performance' },
  { key: 'affective_domain', label: 'Affective Domain' },
  { key: 'psychomotor_skills', label: 'Psychomotor Skills' },
  { key: 'grading_scale', label: 'Grading Scale' },
  { key: 'performance_summary', label: 'Performance Summary' },
  { key: 'attendance_record', label: 'Attendance Record' },
  { key: 'class_teacher_remark', label: "Class Teacher's Remark" },
  { key: 'head_teacher_remark', label: "Head Teacher's Remark" },
];

const PREVIEW_LEVELS: { value: EducationLevelType; label: string }[] = [
  { value: 'NURSERY' as EducationLevelType, label: 'Nursery' },
  { value: 'PRIMARY' as EducationLevelType, label: 'Primary' },
  { value: 'JUNIOR_SECONDARY' as EducationLevelType, label: 'Junior Secondary' },
  { value: 'SENIOR_SECONDARY' as EducationLevelType, label: 'Senior Secondary' },
];

const maxLength = (key: string) =>
  key.startsWith('report_title_') ? 80 : TITLES.some((t) => t.key === key) ? 60 : 30;

const normalise = (rc: RCSettings | undefined) => ({
  labels: { ...(rc?.labels || {}) } as Record<string, string>,
  hide: [...(rc?.hide || [])].sort(),
});

const ReportCardSettings: React.FC = () => {
  const [saved, setSaved] = useState(normalise(undefined));
  const [labels, setLabels] = useState<Record<string, string>>({});
  const [hide, setHide] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [previewLevel, setPreviewLevel] = useState<EducationLevelType>('PRIMARY' as EducationLevelType);
  const [previewing, setPreviewing] = useState(false);

  useEffect(() => {
    let alive = true;
    tenantService
      .getTenantSettings()
      .then((s) => {
        if (!alive) return;
        const rc = normalise(s.report_card);
        setSaved(rc);
        setLabels(rc.labels);
        setHide(rc.hide);
      })
      .catch(() => toast.error('Could not load report card settings.'))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, []);

  const payload = useMemo(() => {
    const cleanLabels: Record<string, string> = {};
    Object.entries(labels).forEach(([k, v]) => {
      const t = (v || '').replace(/\s+/g, ' ').trim();
      if (t) cleanLabels[k] = t;
    });
    return { labels: cleanLabels, hide: [...hide].sort() };
  }, [labels, hide]);

  const dirty = JSON.stringify(payload) !== JSON.stringify(saved);

  const save = async () => {
    setSaving(true);
    try {
      const res = await tenantService.updateTenantSettings({ report_card: payload });
      const rc = normalise(res?.report_card ?? payload);
      setSaved(rc);
      setLabels(rc.labels);
      setHide(rc.hide);
      toast.success('Report card settings saved.');
    } catch (e: any) {
      const msg = e?.response?.data?.report_card?.[0] || e?.message || 'Could not save report card settings.';
      toast.error(String(msg));
    } finally {
      setSaving(false);
    }
  };

  const preview = async () => {
    if (dirty) {
      toast.error('Save your changes first, so the preview shows them.');
      return;
    }
    setPreviewing(true);
    try {
      const blob = await resultService.previewTermReportPDF(previewLevel);
      // A download, not window.open: browsers block a tab opened after the
      // wait for the server.
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `report-card-preview-${previewLevel.toLowerCase()}.pdf`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
      toast.success('Preview downloaded.');
    } catch (e: any) {
      toast.error(e?.message || 'Could not build the preview.');
    } finally {
      setPreviewing(false);
    }
  };

  const toggleHide = (key: string) =>
    setHide((h) => (h.includes(key) ? h.filter((k) => k !== key) : [...h, key]));

  const renderRow = (f: Field) => {
    const hidden = hide.includes(f.key);
    return (
      <div key={f.key} className="flex flex-wrap items-center gap-3 px-3 py-2.5">
        <div className="w-full sm:w-56 shrink-0">
          <p className="text-sm font-medium text-gray-800">{f.label}</p>
          {f.note && <p className="text-[11px] text-gray-500">{f.note}</p>}
        </div>
        <input
          type="text"
          value={labels[f.key] ?? ''}
          placeholder={f.label}
          maxLength={maxLength(f.key)}
          disabled={hidden || saving}
          aria-label={`Wording for ${f.label}`}
          onChange={(e) => setLabels((l) => ({ ...l, [f.key]: e.target.value }))}
          className="flex-1 min-w-[10rem] border border-gray-200 rounded-lg px-3 py-1.5 text-sm placeholder:text-gray-400 focus:outline-none focus:ring-2 focus:ring-black/10 disabled:bg-gray-50 disabled:text-gray-400"
        />
        {f.hideable ? (
          <label className="flex items-center gap-2 text-xs text-gray-700 cursor-pointer select-none w-20">
            <input
              type="checkbox"
              checked={!hidden}
              disabled={saving}
              onChange={() => toggleHide(f.key)}
              className="h-4 w-4 accent-black"
            />
            Show
          </label>
        ) : (
          <span className="w-20" />
        )}
      </div>
    );
  };

  if (loading) {
    return <p className="text-sm text-gray-500 p-6">Loading report card settings…</p>;
  }

  return (
    <div className="p-6 space-y-5">
      <p className="text-xs text-gray-500">
        Change how your printed term reports read. Type your own wording in any box; leave it
        empty to keep the wording shown in grey. Untick <strong>Show</strong> to leave a detail or
        column off. These choices apply only to your school&apos;s reports.
      </p>

      <section className="space-y-2">
        <h3 className="text-sm font-semibold text-gray-900">Pupil details</h3>
        <div className="divide-y divide-gray-100 border border-gray-200 rounded-xl">{HEADER.map(renderRow)}</div>
      </section>

      <section className="space-y-2">
        <h3 className="text-sm font-semibold text-gray-900">Results table columns</h3>
        <div className="divide-y divide-gray-100 border border-gray-200 rounded-xl">{COLUMNS.map(renderRow)}</div>
      </section>

      <section className="space-y-2">
        <h3 className="text-sm font-semibold text-gray-900">Titles and headings</h3>
        <div className="divide-y divide-gray-100 border border-gray-200 rounded-xl">{TITLES.map(renderRow)}</div>
      </section>

      <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-gray-100">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={save}
            disabled={!dirty || saving}
            className="inline-flex items-center gap-1.5 bg-black text-white text-sm font-medium px-4 py-2 rounded-lg disabled:opacity-40 disabled:cursor-not-allowed"
          >
            <Save className="h-4 w-4" />
            {saving ? 'Saving…' : 'Save'}
          </button>
          <button
            type="button"
            onClick={() => {
              setLabels(saved.labels);
              setHide(saved.hide);
            }}
            disabled={!dirty || saving}
            className="inline-flex items-center gap-1.5 text-sm text-gray-600 px-3 py-2 rounded-lg hover:bg-gray-100 disabled:opacity-40 disabled:cursor-not-allowed"
          >
            <RotateCcw className="h-4 w-4" />
            Undo changes
          </button>
        </div>
        <div className="flex items-center gap-2">
          <select
            value={previewLevel}
            onChange={(e) => setPreviewLevel(e.target.value as EducationLevelType)}
            aria-label="Level to preview"
            className="border border-gray-200 rounded-lg px-2 py-2 text-sm"
          >
            {PREVIEW_LEVELS.map((l) => (
              <option key={l.value} value={l.value}>
                {l.label}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={preview}
            disabled={previewing}
            className="inline-flex items-center gap-1.5 border border-gray-300 text-sm font-medium px-4 py-2 rounded-lg hover:bg-gray-50 disabled:opacity-50"
          >
            <Download className="h-4 w-4" />
            {previewing ? 'Building…' : 'Preview a report'}
          </button>
        </div>
      </div>
      <p className="text-[11px] text-gray-400">
        The preview prints your school&apos;s most recent report at that level with these settings. It
        changes nothing for parents.
      </p>
    </div>
  );
};

export default ReportCardSettings;
