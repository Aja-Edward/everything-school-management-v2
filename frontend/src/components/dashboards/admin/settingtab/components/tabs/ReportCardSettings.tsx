import React, { useEffect, useMemo, useState } from 'react';
import { Download, RotateCcw, Save } from 'lucide-react';
import { toast } from 'react-hot-toast';
import tenantService, {
  ReportCardColors,
  ReportCardSettings as RCSettings,
} from '@/services/TenantService';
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

// The report's own colours (what "Default" prints).
const DEFAULT_PRIMARY = '#1e40af';
const DEFAULT_SECONDARY = '#1e3a8a';
const MIN_CONTRAST = 3; // must match backend report_card.MIN_CONTRAST
const HEX = /^#[0-9a-fA-F]{6}$/;

/** Contrast of white writing on this colour (WCAG). */
const contrastWithWhite = (hex: string) => {
  const ch = (i: number) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  const lum = 0.2126 * ch(1) + 0.7152 * ch(3) + 0.0722 * ch(5);
  return 1.05 / (lum + 0.05);
};

/** As the backend does for brand colours: darken until white writing reads. */
const darkenUntilReadable = (hex: string) => {
  let rgb = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
  const toHex = (v: number[]) =>
    '#' + v.map((c) => Math.max(0, Math.min(255, Math.round(c))).toString(16).padStart(2, '0')).join('');
  for (let n = 0; n < 40 && contrastWithWhite(toHex(rgb)) < MIN_CONTRAST; n++) {
    rgb = rgb.map((c) => c * 0.92);
  }
  return toHex(rgb);
};

type Colors = { mode: ReportCardColors['mode']; primary: string; secondary: string };

const normalise = (rc: RCSettings | undefined) => ({
  labels: { ...(rc?.labels || {}) } as Record<string, string>,
  hide: [...(rc?.hide || [])].sort(),
  colors: {
    mode: rc?.colors?.mode || 'default',
    primary: rc?.colors?.primary || DEFAULT_PRIMARY,
    secondary: rc?.colors?.secondary || DEFAULT_SECONDARY,
  } as Colors,
});

/** What is sent and compared: custom colours only matter in custom mode. */
const colorsPayload = (c: Colors): ReportCardColors | undefined =>
  c.mode === 'default'
    ? undefined
    : c.mode === 'brand'
      ? { mode: 'brand' }
      : { mode: 'custom', primary: c.primary.toLowerCase(), secondary: c.secondary.toLowerCase() };

const Swatch: React.FC<{ color: string; label: string }> = ({ color, label }) => (
  <span className="inline-flex items-center gap-1.5 text-xs text-gray-600">
    <span className="h-4 w-4 rounded border border-gray-300" style={{ background: color }} />
    {label}
  </span>
);

const ReportCardSettings: React.FC = () => {
  const [saved, setSaved] = useState(normalise(undefined));
  const [labels, setLabels] = useState<Record<string, string>>({});
  const [hide, setHide] = useState<string[]>([]);
  const [colors, setColors] = useState<Colors>(normalise(undefined).colors);
  const [brand, setBrand] = useState<{ primary: string; secondary: string } | null>(null);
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
        setColors(rc.colors);
        const bp = (s as any).primary_color;
        const bs = (s as any).secondary_color;
        if (HEX.test(bp || '') && HEX.test(bs || '')) setBrand({ primary: bp, secondary: bs });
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
    const out: RCSettings = { labels: cleanLabels, hide: [...hide].sort() };
    const c = colorsPayload(colors);
    if (c) out.colors = c;
    return out;
  }, [labels, hide, colors]);

  const savedPayload = useMemo(() => {
    const out: RCSettings = { labels: saved.labels, hide: saved.hide };
    const c = colorsPayload(saved.colors);
    if (c) out.colors = c;
    return out;
  }, [saved]);

  const dirty = JSON.stringify(payload) !== JSON.stringify(savedPayload);

  const colorProblem =
    colors.mode !== 'custom'
      ? null
      : (['primary', 'secondary'] as const)
          .map((k) => {
            const v = colors[k];
            const name = k === 'primary' ? 'Primary' : 'Secondary';
            if (!HEX.test(v)) return `${name} colour must look like #1E40AF.`;
            if (contrastWithWhite(v) < MIN_CONTRAST)
              return `${name} colour is too light: white writing on it would be hard to read.`;
            return null;
          })
          .find(Boolean) || null;

  const save = async () => {
    if (colorProblem) {
      toast.error(colorProblem);
      return;
    }
    setSaving(true);
    try {
      const res = await tenantService.updateTenantSettings({ report_card: payload });
      const rc = normalise(res?.report_card ?? payload);
      setSaved(rc);
      setLabels(rc.labels);
      setHide(rc.hide);
      setColors(rc.colors);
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
        <h3 className="text-sm font-semibold text-gray-900">Colours</h3>
        <div className="border border-gray-200 rounded-xl p-3 space-y-3">
          <div role="radiogroup" aria-label="Report colours" className="flex flex-wrap gap-2">
            {([
              { mode: 'default', text: 'Default (blue)' },
              { mode: 'brand', text: 'School brand colours' },
              { mode: 'custom', text: 'Choose colours' },
            ] as const).map((o) => (
              <button
                key={o.mode}
                type="button"
                role="radio"
                aria-checked={colors.mode === o.mode}
                disabled={saving || (o.mode === 'brand' && !brand)}
                onClick={() => setColors((c) => ({ ...c, mode: o.mode }))}
                className={`px-3 py-1.5 text-xs font-medium rounded-lg border transition-colors disabled:opacity-40 disabled:cursor-not-allowed ${
                  colors.mode === o.mode
                    ? 'bg-black text-white border-black'
                    : 'border-gray-200 text-gray-700 hover:border-gray-400'
                }`}
              >
                {o.text}
              </button>
            ))}
          </div>

          {colors.mode === 'default' && (
            <div className="flex flex-wrap gap-4">
              <Swatch color={DEFAULT_PRIMARY} label="Primary" />
              <Swatch color={DEFAULT_SECONDARY} label="Secondary" />
            </div>
          )}

          {colors.mode === 'brand' && brand && (
            <div className="space-y-1">
              <div className="flex flex-wrap gap-4">
                <Swatch color={darkenUntilReadable(brand.primary)} label="Primary" />
                <Swatch color={darkenUntilReadable(brand.secondary)} label="Secondary" />
              </div>
              <p className="text-[11px] text-gray-500">
                Your school&apos;s brand colours (Settings › Design). A brand colour too light for
                white writing prints a little darker, as shown.
              </p>
            </div>
          )}

          {colors.mode === 'custom' && (
            <div className="space-y-2">
              <div className="flex flex-wrap gap-4">
                {(['primary', 'secondary'] as const).map((k) => (
                  <label key={k} className="flex items-center gap-2 text-sm text-gray-800">
                    <span className="w-20">{k === 'primary' ? 'Primary' : 'Secondary'}</span>
                    <input
                      type="color"
                      value={HEX.test(colors[k]) ? colors[k] : '#000000'}
                      disabled={saving}
                      onChange={(e) => setColors((c) => ({ ...c, [k]: e.target.value }))}
                      aria-label={`${k} colour picker`}
                      className="h-8 w-10 rounded border border-gray-200 bg-white p-0.5"
                    />
                    <input
                      type="text"
                      value={colors[k]}
                      maxLength={7}
                      disabled={saving}
                      onChange={(e) => setColors((c) => ({ ...c, [k]: e.target.value.trim() }))}
                      aria-label={`${k} colour code`}
                      className="w-24 border border-gray-200 rounded-lg px-2 py-1 text-sm font-mono"
                    />
                  </label>
                ))}
              </div>
              <p className="text-[11px] text-gray-500">
                Primary colours the borders, headings and title bar; secondary colours the labels
                and table headings. Pale shades are made from the primary colour.
              </p>
              {colorProblem && <p className="text-xs text-red-600">{colorProblem}</p>}
            </div>
          )}
        </div>
      </section>

      <section className="space-y-2">
        <h3 className="text-sm font-semibold text-gray-900">Student photo</h3>
        <label className="flex items-start justify-between gap-4 border border-gray-200 rounded-xl p-3 cursor-pointer">
          <span>
            <span className="block text-sm font-medium text-gray-800">Show the pupil&apos;s photo</span>
            <span className="block text-[11px] text-gray-500">
              Printed beside the school name when the pupil has a photo. The Developmental Nursery
              report has no photo.
            </span>
          </span>
          <input
            type="checkbox"
            checked={!hide.includes('student_photo')}
            disabled={saving}
            onChange={() => toggleHide('student_photo')}
            className="h-4 w-4 mt-1 accent-black"
          />
        </label>
      </section>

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
              setColors(saved.colors);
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
