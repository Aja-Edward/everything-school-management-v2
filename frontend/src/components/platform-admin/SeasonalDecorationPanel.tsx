/**
 * Seasonal Decoration Panel
 *
 * One setting for every school's public pages: a small image hung on the
 * corner of the "Portal Login" button (a Santa hat, a moon and star) and an
 * optional message in the hero. Switch it on for the season and off after;
 * the optional dates switch it off by themselves. Schools that don't keep
 * the occasion (a Muslim school at Christmas, a Christian school at Eid)
 * can be exempted, and their pages never show it.
 */

import React, { useEffect, useRef, useState } from 'react';
import { AlertCircle, CheckCircle, Loader2, Save, Trash2, Upload, X } from 'lucide-react';
import api, { API_BASE_URL, buildUploadHeaders } from '@/services/api';

interface Decoration {
  image_url: string;
  message: string;
  is_enabled: boolean;
  starts_on: string | null;
  ends_on: string | null;
  exempt_schools: string[];
  is_showing: boolean;
  updated_at?: string;
}

interface School { id: string; name: string; }

const EMPTY: Decoration = {
  image_url: '', message: '', is_enabled: false,
  starts_on: null, ends_on: null, exempt_schools: [], is_showing: false,
};

const ENDPOINT = '/api/tenants/seasonal-decoration/';
const MAX_MESSAGE = 140;

const inputCls = "w-full px-3 py-2 border border-gray-300 rounded-lg text-sm text-gray-900 placeholder:text-gray-400 focus:outline-none focus:ring-2 focus:ring-black focus:border-black";

const errorText = (err: any, fallback: string): string => {
  const data = err?.response?.data;
  if (data?.detail) return data.detail;
  if (data && typeof data === 'object') {
    const first = Object.values(data)[0];
    if (Array.isArray(first) && first.length) return String(first[0]);
  }
  return err?.message || fallback;
};

const SeasonalDecorationPanel: React.FC = () => {
  const [data, setData] = useState<Decoration>(EMPTY);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [schools, setSchools] = useState<School[]>([]);
  const [schoolQuery, setSchoolQuery] = useState('');
  const fileRef = useRef<HTMLInputElement>(null);

  // The response carries every school's name for the exempt picker.
  const apply = (res: any) => {
    const { schools: list, ...rest } = res ?? {};
    if (Array.isArray(list)) setSchools(list);
    setData({ ...EMPTY, ...rest });
  };

  useEffect(() => {
    (async () => {
      try {
        apply(await api.get(ENDPOINT));
      } catch (err: any) {
        setError(errorText(err, 'Failed to load the seasonal decoration.'));
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const set = <K extends keyof Decoration>(key: K, value: Decoration[K]) =>
    setData(prev => ({ ...prev, [key]: value }));

  const flashSaved = () => {
    setSaved(true);
    setTimeout(() => setSaved(false), 2500);
  };

  const save = async (patch?: Partial<Decoration>) => {
    setSaving(true);
    setError(null);
    try {
      const body = patch ?? {
        message: data.message,
        is_enabled: data.is_enabled,
        starts_on: data.starts_on || null,
        ends_on: data.ends_on || null,
        exempt_schools: data.exempt_schools,
      };
      apply(await api.patch(ENDPOINT, body));
      flashSaved();
    } catch (err: any) {
      setError(errorText(err, 'Failed to save. Please check the fields and try again.'));
    } finally {
      setSaving(false);
    }
  };

  const upload = async (file: File) => {
    setUploading(true);
    setError(null);
    try {
      const fd = new FormData();
      fd.append('image', file);
      const response = await fetch(`${API_BASE_URL}/tenants/seasonal-decoration/image/`, {
        method: 'POST',
        body: fd,
        credentials: 'include',
        headers: await buildUploadHeaders(),
      });
      const res = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(res?.detail || 'The image could not be uploaded.');
      setData(prev => ({ ...prev, image_url: res.image_url, is_showing: res.is_showing }));
      flashSaved();
    } catch (err: any) {
      setError(err?.message || 'The image could not be uploaded.');
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  const removeImage = async () => {
    setUploading(true);
    setError(null);
    try {
      const res = await api.delete('/api/tenants/seasonal-decoration/image/');
      setData(prev => ({ ...prev, image_url: '', is_showing: res?.is_showing ?? false }));
    } catch (err: any) {
      setError(errorText(err, 'The image could not be removed.'));
    } finally {
      setUploading(false);
    }
  };

  const toggleExempt = (id: string) =>
    set('exempt_schools', data.exempt_schools.includes(id)
      ? data.exempt_schools.filter(x => x !== id)
      : [...data.exempt_schools, id]);

  const q = schoolQuery.trim().toLowerCase();
  const filteredSchools = q ? schools.filter(s => s.name.toLowerCase().includes(q)) : schools;

  if (loading) {
    return (
      <div className="flex items-center justify-center py-24">
        <Loader2 className="w-6 h-6 text-gray-400 animate-spin" />
      </div>
    );
  }

  return (
    <section className="bg-white rounded-xl border border-gray-200 p-5 space-y-5">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h3 className="text-sm font-bold text-gray-900">Seasonal Decoration</h3>
          <p className="text-xs text-gray-500 mt-1 max-w-xl">
            Shown on every school's public pages: the image hangs on the corner of the
            "Portal Login" button, and the message appears in the homepage hero.
            Schools see it within about ten minutes of saving.
          </p>
        </div>
        <span className={`shrink-0 text-xs font-semibold px-2.5 py-1 rounded-full ${
          data.is_showing ? 'bg-green-50 text-green-700' : 'bg-gray-100 text-gray-600'
        }`}>
          {data.is_showing ? 'Showing now' : 'Not showing'}
        </span>
      </div>

      {error && (
        <div className="flex items-start gap-2.5 border border-gray-200 rounded-lg p-3 text-sm text-gray-800">
          <AlertCircle className="w-4 h-4 mt-0.5 shrink-0 text-gray-500" />
          <p>{error}</p>
        </div>
      )}

      {/* Image + live preview */}
      <div className="grid sm:grid-cols-2 gap-5">
        <div>
          <p className="block text-xs font-semibold uppercase tracking-wide text-gray-500 mb-1.5">Image</p>
          <div className="flex items-center gap-2">
            <button type="button" onClick={() => fileRef.current?.click()} disabled={uploading}
              className="inline-flex items-center gap-1.5 px-3 py-2 border border-gray-300 rounded-lg text-sm font-medium text-gray-800 hover:bg-gray-50 disabled:opacity-50">
              {uploading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Upload className="w-4 h-4" />}
              {data.image_url ? 'Replace image' : 'Upload image'}
            </button>
            {data.image_url && (
              <button type="button" onClick={removeImage} disabled={uploading}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg text-sm font-medium text-gray-600 hover:bg-gray-50 disabled:opacity-50">
                <Trash2 className="w-4 h-4" /> Remove
              </button>
            )}
            <input ref={fileRef} type="file" className="hidden"
              accept="image/png,image/webp,image/gif,image/jpeg,image/svg+xml"
              onChange={e => { const f = e.target.files?.[0]; if (f) upload(f); }} />
          </div>
          <p className="text-xs text-gray-400 mt-1.5">
            A small PNG with a transparent background works best (under 1 MB). It is shown about 40px wide.
          </p>
        </div>

        <div>
          <p className="block text-xs font-semibold uppercase tracking-wide text-gray-500 mb-1.5">Preview</p>
          <div className="flex items-center justify-center h-24 rounded-lg bg-gray-50 border border-dashed border-gray-200">
            <span className="relative inline-block px-5 py-2 rounded-xl text-sm font-semibold text-white bg-gray-900">
              Portal Login
              {data.image_url && (
                <img src={data.image_url} alt="" aria-hidden="true"
                  className="pointer-events-none select-none absolute -top-5 -right-4 w-10 h-10 object-contain rotate-[18deg]" />
              )}
            </span>
          </div>
        </div>
      </div>

      <div>
        <label htmlFor="seasonal-message" className="block text-xs font-semibold uppercase tracking-wide text-gray-500 mb-1.5">
          Message (optional)
        </label>
        <input id="seasonal-message" className={inputCls} value={data.message} maxLength={MAX_MESSAGE}
          onChange={e => set('message', e.target.value)}
          placeholder="e.g. Merry Christmas from all of us" />
        <p className="text-xs text-gray-400 mt-1">
          Shown in the hero of each school's homepage. Leave empty for none. {data.message.length}/{MAX_MESSAGE}
        </p>
      </div>

      <div className="grid sm:grid-cols-2 gap-4">
        <div>
          <label htmlFor="seasonal-start" className="block text-xs font-semibold uppercase tracking-wide text-gray-500 mb-1.5">
            Show from (optional)
          </label>
          <input id="seasonal-start" type="date" className={inputCls} value={data.starts_on ?? ''}
            onChange={e => set('starts_on', e.target.value || null)} />
        </div>
        <div>
          <label htmlFor="seasonal-end" className="block text-xs font-semibold uppercase tracking-wide text-gray-500 mb-1.5">
            Show until (optional)
          </label>
          <input id="seasonal-end" type="date" className={inputCls} value={data.ends_on ?? ''}
            onChange={e => set('ends_on', e.target.value || null)} />
          <p className="text-xs text-gray-400 mt-1">Hidden after this day, even if left switched on.</p>
        </div>
      </div>

      {/* Exempt schools */}
      <div>
        <p className="block text-xs font-semibold uppercase tracking-wide text-gray-500 mb-1.5">
          Exempt schools ({data.exempt_schools.length})
        </p>
        <p className="text-xs text-gray-400 mb-2">
          Ticked schools never show the image or message, e.g. a Muslim school at Christmas
          or a Christian school at Eid. Check this list when you change the season.
        </p>
        {data.exempt_schools.length > 0 && (
          <div className="flex flex-wrap gap-1.5 mb-2">
            {data.exempt_schools.map(id => {
              const name = schools.find(s => s.id === id)?.name ?? 'Unknown school';
              return (
                <button key={id} type="button" onClick={() => toggleExempt(id)}
                  aria-label={`Stop exempting ${name}`}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-gray-100 text-xs font-medium text-gray-800 hover:bg-gray-200">
                  {name} <X className="w-3 h-3" aria-hidden="true" />
                </button>
              );
            })}
          </div>
        )}
        <input className={inputCls} value={schoolQuery} onChange={e => setSchoolQuery(e.target.value)}
          placeholder="Search schools" aria-label="Search schools to exempt" />
        <div className="mt-2 max-h-48 overflow-y-auto border border-gray-200 rounded-lg divide-y divide-gray-100">
          {filteredSchools.length === 0 ? (
            <p className="px-3 py-2 text-sm text-gray-400">No schools match.</p>
          ) : filteredSchools.map(school => (
            <label key={school.id} className="flex items-center gap-2.5 px-3 py-2 text-sm text-gray-800 cursor-pointer hover:bg-gray-50">
              <input type="checkbox" className="w-4 h-4 accent-black"
                checked={data.exempt_schools.includes(school.id)}
                onChange={() => toggleExempt(school.id)} />
              {school.name}
            </label>
          ))}
        </div>
        <p className="text-xs text-gray-400 mt-1">Press Save to apply.</p>
      </div>

      <div className="flex items-center justify-between gap-4 pt-1">
        <label className="inline-flex items-center gap-2.5 cursor-pointer select-none">
          <input type="checkbox" className="w-4 h-4 accent-black" checked={data.is_enabled}
            onChange={e => set('is_enabled', e.target.checked)} />
          <span className="text-sm font-medium text-gray-900">Switched on</span>
        </label>
        <div className="flex items-center gap-3">
          {saved && (
            <span className="inline-flex items-center gap-1 text-xs text-gray-600">
              <CheckCircle className="w-3.5 h-3.5" /> Saved
            </span>
          )}
          <button type="button" onClick={() => save()} disabled={saving}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-black text-white text-sm font-semibold hover:bg-gray-800 disabled:opacity-50">
            {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
            Save
          </button>
        </div>
      </div>
    </section>
  );
};

export default SeasonalDecorationPanel;
