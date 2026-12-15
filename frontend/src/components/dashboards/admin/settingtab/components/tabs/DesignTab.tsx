import React, { useState, useEffect, useRef } from 'react';
import { Palette, Save, Loader2, RotateCcw, Check, AlertCircle } from 'lucide-react';
import { useDesign } from '@/contexts/DesignContext';
// eslint-disable-next-line @typescript-eslint/no-unused-vars
import DesignSettingsService, { DesignSettings } from '@/services/DesignSettingsService';
import { THEMES, themeById, themeSwatch } from '@/theme/themes';

interface DesignTabProps {
  onSettingsUpdate?: (settings: any) => void;
}

// The themes and what each changes live in src/theme/themes.ts.

const fonts = [
  { value: 'Inter',       label: 'Inter',         sample: 'Aa' },
  { value: 'Roboto',      label: 'Roboto',        sample: 'Aa' },
  { value: 'Open Sans',   label: 'Open Sans',     sample: 'Aa' },
  { value: 'Poppins',     label: 'Poppins',       sample: 'Aa' },
  { value: 'Montserrat',  label: 'Montserrat',    sample: 'Aa' },
];

const DEFAULTS: Pick<DesignSettings, 'primary_color' | 'secondary_color' | 'theme' | 'typography'> = {
  primary_color: '#3B82F6',
  secondary_color: '#10B981',
  theme: 'default',
  typography: 'Inter',
};

const QUICK_COLOURS = ['#3B82F6','#8B5CF6','#EF4444','#F97316','#10B981','#06B6D4','#EC4899','#6366F1','#84CC16','#F59E0B','#1E293B','#334155'];
const HEX6 = /^#[0-9A-Fa-f]{6}$/;

/** A small drawing of the portal in a theme: sidebar, header, card and button. */
const ThemePreview: React.FC<{ id: string; primary: string; secondary: string }> = ({ id, primary, secondary }) => {
  const sw = themeSwatch(id, HEX6.test(primary) ? primary : '#3B82F6', HEX6.test(secondary) ? secondary : '#10B981');
  const shadow = {
    standard: '0 4px 6px -1px rgb(0 0 0 / 0.1)',
    flat: `0 0 0 1px ${sw.border}`,
    crisp: '0 2px 4px -1px rgb(0 0 0 / 0.16)',
    soft: '0 6px 14px -6px rgb(0 0 0 / 0.14)',
    lifted: `0 8px 16px -8px ${sw.accent}`,
  }[sw.shadow];
  const r = `calc(${sw.radius} * 0.6)`;
  return (
    <div className="h-24 w-full flex" style={{ background: sw.page }} aria-hidden>
      <div className="w-1/4 h-full flex flex-col gap-1 p-1.5" style={{ background: '#ffffff', borderRight: `1px solid ${sw.border}` }}>
        <div className="h-3 w-3" style={{ background: sw.ink, borderRadius: r }} />
        <div className="h-2" style={{ background: sw.ink, borderRadius: r }} />
        <div className="h-1.5 w-4/5" style={{ background: sw.border, borderRadius: r }} />
        <div className="h-1.5 w-3/5" style={{ background: sw.border, borderRadius: r }} />
      </div>
      <div className="flex-1 p-1.5 flex flex-col gap-1.5">
        <div className="h-4 flex items-center px-1" style={{ background: sw.ink, borderRadius: r }}>
          <div className="h-1 w-1/2 bg-white/70" style={{ borderRadius: r }} />
        </div>
        <div className="flex-1 bg-white p-1.5 flex flex-col gap-1" style={{ borderRadius: r, boxShadow: shadow }}>
          <div className="h-1.5 w-2/3" style={{ background: sw.text, borderRadius: r, opacity: 0.8 }} />
          <div className="h-1 w-full" style={{ background: sw.border, borderRadius: r }} />
          <div className="flex gap-1 mt-auto">
            <div className="h-2.5 w-8" style={{ background: sw.accent, borderRadius: r }} />
            <div className="h-2.5 w-5" style={{ background: sw.accentSoft, borderRadius: r }} />
            <div className="h-2.5 w-2.5 rounded-full" style={{ background: sw.second }} />
          </div>
        </div>
      </div>
    </div>
  );
};

/** A colour box with a picker, hex field and quick colours. */
const ColourField: React.FC<{
  title: string; hint: string; value: string; onChange: (v: string) => void;
}> = ({ title, hint, value, onChange }) => (
  <div>
    <h3 className="text-sm font-semibold text-gray-700 uppercase tracking-wider mb-1">{title}</h3>
    <p className="text-xs text-gray-500 mb-3">{hint}</p>
    <div className="flex items-center gap-4 p-4 bg-gray-50 rounded-2xl border border-gray-100">
      <label className="cursor-pointer">
        <div className="w-12 h-12 rounded-xl border-2 border-white shadow-md transition-transform hover:scale-105"
          style={{ backgroundColor: value }} />
        <input type="color" value={HEX6.test(value) ? value : '#000000'}
          onChange={e => onChange(e.target.value)} className="sr-only" aria-label={`${title} picker`} />
      </label>
      <div className="flex-1">
        <p className="text-xs text-gray-500 mb-1 font-medium">Hex value</p>
        <input type="text" value={value} aria-label={`${title} hex value`}
          onChange={e => { const v = e.target.value; if (/^#[0-9A-Fa-f]{0,6}$/.test(v)) onChange(v); }}
          className="w-full font-mono text-sm px-3 py-2 rounded-lg border border-gray-200 bg-white focus:outline-none focus:ring-2 focus:ring-primary-500" />
      </div>
    </div>
    <div className="flex flex-wrap gap-2 mt-3">
      {QUICK_COLOURS.map(c => (
        <button key={c} type="button" onClick={() => onChange(c)} title={c}
          className={`w-7 h-7 rounded-lg border-2 transition-transform hover:scale-110 focus:outline-none
            ${value.toLowerCase() === c.toLowerCase() ? 'border-gray-900 scale-110' : 'border-transparent'}`}
          style={{ backgroundColor: c }} />
      ))}
    </div>
  </div>
);

const DesignTab: React.FC<DesignTabProps> = ({ onSettingsUpdate }) => {
  const { settings: liveSettings, updateSettings: updateDesignCtx, applyDesignSettings } = useDesign();

  const [s, setS] = useState(DEFAULTS);
  const [orig, setOrig] = useState(DEFAULTS);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [toast, setToast] = useState<{ msg: string; ok: boolean } | null>(null);
  const ready = useRef(false);

  useEffect(() => {
    if (ready.current) return;
    ready.current = true;
    DesignSettingsService.getDesignSettings().then(d => {
      const cur = { primary_color: d.primary_color, secondary_color: d.secondary_color || '#10B981', theme: d.theme, typography: d.typography };
      setS(cur); setOrig(cur);
      DesignSettingsService.applyDesignSettings(d);
      updateDesignCtx(d);
    }).catch(() => {}).finally(() => setLoading(false));
  }, []);

  const changed = JSON.stringify(s) !== JSON.stringify(orig);
  const coloursValid = HEX6.test(s.primary_color) && HEX6.test(s.secondary_color);

  // Live preview: the whole portal shows the choice before it is saved.
  const savedRef = useRef(liveSettings);
  savedRef.current = liveSettings;
  useEffect(() => {
    if (loading || !savedRef.current || !coloursValid) return;
    applyDesignSettings({ ...savedRef.current, ...s } as any);
  }, [s, loading, coloursValid, applyDesignSettings]);
  // Leaving without saving puts the saved design back.
  useEffect(() => () => {
    if (savedRef.current) applyDesignSettings(savedRef.current);
  }, [applyDesignSettings]);

  const save = async () => {
    if (!coloursValid) {
      setToast({ msg: 'Colours must be six-digit hex values, like #1E40AF.', ok: false });
      setTimeout(() => setToast(null), 3000);
      return;
    }
    setSaving(true);
    try {
      const full = await DesignSettingsService.getDesignSettings();
      const payload = { ...full, ...s };
      const saved = await DesignSettingsService.updateDesignSettings(payload);
      DesignSettingsService.applyDesignSettings(saved);
      updateDesignCtx(saved);
      const next = { primary_color: saved.primary_color, secondary_color: saved.secondary_color || '#10B981', theme: saved.theme, typography: saved.typography };
      setOrig(next); setS(next);
      setToast({ msg: 'Design saved!', ok: true });
      if (onSettingsUpdate) onSettingsUpdate(saved);
    } catch {
      setToast({ msg: 'Failed to save. Please try again.', ok: false });
    } finally {
      setSaving(false);
      setTimeout(() => setToast(null), 3000);
    }
  };

  const reset = () => { setS({ ...DEFAULTS }); };

  if (loading) {
    return (
      <div className="flex items-center justify-center py-24">
        <Loader2 className="w-7 h-7 animate-spin text-primary-600" />
      </div>
    );
  }

  return (
    <div className="p-6 space-y-8 max-w-4xl">

      {/* Toast */}
      {toast && (
        <div className={`fixed top-5 right-5 z-50 flex items-center gap-2 px-4 py-3 rounded-xl shadow-lg text-sm font-medium text-white
          ${toast.ok ? 'bg-green-600' : 'bg-red-600'}`}>
          {toast.ok ? <Check className="w-4 h-4" /> : <AlertCircle className="w-4 h-4" />}
          {toast.msg}
        </div>
      )}

      {/* Header + actions */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 bg-gradient-to-br from-pink-500 to-orange-500 rounded-xl flex items-center justify-center">
            <Palette className="w-5 h-5 text-white" />
          </div>
          <div>
            <h2 className="text-lg font-bold text-gray-900">Design</h2>
            <p className="text-xs text-gray-500">Theme, colour, and font — applied across the entire portal</p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button onClick={reset} title="Reset to defaults"
            className="p-2 rounded-lg border border-gray-200 text-gray-500 hover:bg-gray-50 transition-colors">
            <RotateCcw className="w-4 h-4" />
          </button>
          {changed && (
            <button onClick={save} disabled={saving}
              className="inline-flex items-center gap-2 px-5 py-2 bg-primary-600 text-white text-sm font-semibold rounded-xl hover:bg-primary-700 disabled:opacity-50 transition-colors">
              {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
              {saving ? 'Saving…' : 'Save'}
            </button>
          )}
        </div>
      </div>

      {/* ── Colours ── */}
      <section className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <ColourField title="Primary Colour"
          hint="Buttons, links, highlights and active items across the portal."
          value={s.primary_color} onChange={v => setS(p => ({ ...p, primary_color: v }))} />
        <ColourField title="Secondary Colour"
          hint="Second accents, badges and gradients. Also used by the report card's brand colours."
          value={s.secondary_color} onChange={v => setS(p => ({ ...p, secondary_color: v }))} />
      </section>

      {/* ── Theme ── */}
      <section>
        <h3 className="text-sm font-semibold text-gray-700 uppercase tracking-wider mb-1">Theme</h3>
        <p className="text-xs text-gray-500 mb-4">
          Each theme sets the greys, corners, shadows and how strongly your colours show, on
          every screen for staff, pupils and parents. Click one to see it on this page now; it
          only applies once you save.
        </p>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          {THEMES.map(t => {
            const selected = themeById(s.theme).id === t.id;
            return (
              <button key={t.id} type="button" onClick={() => setS(p => ({ ...p, theme: t.id }))}
                aria-pressed={selected}
                className={`group relative text-left rounded-2xl overflow-hidden border-2 bg-white transition-all focus:outline-none
                  ${selected ? 'border-primary-500 ring-2 ring-primary-200' : 'border-gray-100 hover:border-gray-300'}`}>
                <ThemePreview id={t.id} primary={s.primary_color} secondary={s.secondary_color} />
                <div className="px-3 py-2.5 border-t border-gray-100">
                  <p className={`text-sm font-semibold ${selected ? 'text-primary-700' : 'text-gray-900'}`}>{t.name}</p>
                  <p className="text-xs text-gray-500 leading-snug">{t.tagline}</p>
                  <p className="text-[11px] text-gray-400 mt-1">Best for: {t.bestFor}</p>
                </div>
                {selected && (
                  <div className="absolute top-1.5 right-1.5 w-5 h-5 bg-primary-600 rounded-full flex items-center justify-center">
                    <Check className="w-3 h-3 text-white" />
                  </div>
                )}
              </button>
            );
          })}
        </div>
      </section>

      {/* ── Typography ── */}
      <section>
        <h3 className="text-sm font-semibold text-gray-700 uppercase tracking-wider mb-4">Typography</h3>
        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3">
          {fonts.map(f => (
            <button key={f.value} onClick={() => setS(p => ({ ...p, typography: f.value as DesignSettings['typography'] }))}
              className={`p-4 rounded-xl border-2 text-left transition-all focus:outline-none
                ${s.typography === f.value ? 'border-primary-500 bg-primary-50' : 'border-gray-200 hover:border-gray-300 bg-white'}`}>
              <span className="block text-2xl font-bold text-gray-800 mb-1" style={{ fontFamily: f.value }}>
                Aa
              </span>
              <span className={`text-sm font-medium ${s.typography === f.value ? 'text-primary-700' : 'text-gray-600'}`}>
                {f.label}
              </span>
              <p className="text-xs text-gray-400 mt-0.5" style={{ fontFamily: f.value }}>
                The quick brown fox
              </p>
            </button>
          ))}
        </div>
      </section>

      {/* Unsaved indicator */}
      {changed && (
        <div className="flex items-center justify-between pt-4 border-t border-gray-100">
          <p className="text-sm text-amber-600 font-medium">You have unsaved changes</p>
          <button onClick={save} disabled={saving}
            className="inline-flex items-center gap-2 px-6 py-2.5 bg-primary-600 text-white text-sm font-semibold rounded-xl hover:bg-primary-700 disabled:opacity-50 transition-colors">
            {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
            {saving ? 'Saving…' : 'Save Changes'}
          </button>
        </div>
      )}
    </div>
  );
};

export default DesignTab;
