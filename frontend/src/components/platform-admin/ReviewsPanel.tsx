/**
 * Reviews Panel
 *
 * Make a feedback link for a school, send it by WhatsApp or email (or copy
 * it), and see what came back. Each link takes one review, which goes straight
 * onto the homepage's reviews section; the platform admin can hide one again
 * or correct the school it is credited to (that name comes from the link we
 * made, not from the school), but never change what the school wrote.
 */

import React, { useCallback, useEffect, useState } from 'react';
import {
  Loader2, AlertCircle, Copy, CheckCircle, MessageCircle, Mail, Star, Eye, EyeOff, Trash2, RefreshCw, Link2, Pencil,
} from 'lucide-react';
import api from '@/services/api';

interface Invite {
  id: number;
  token: string;
  tenant: string | null;
  school_name: string;
  sent_to: string;
  created_at: string;
  review: { id: number; rating: number; is_published: boolean } | null;
}

interface Review {
  id: number;
  school_name: string;
  reviewer_name: string;
  reviewer_role: string;
  location: string;
  rating: number;
  comment: string;
  is_published: boolean;
  created_at: string;
}

interface TenantOption { id: string; name: string; }

const inputCls = 'w-full px-3 py-2 border border-gray-300 rounded-lg text-sm text-gray-900 focus:outline-none focus:ring-2 focus:ring-black focus:border-black';
const smallBtn = 'inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-gray-200 bg-white text-xs font-semibold text-gray-800 hover:border-gray-900 transition-colors';

const linkFor = (token: string) => `${window.location.origin}/review/${token}`;

const inviteMessage = (invite: Invite) => {
  const name = invite.sent_to.trim().split(/\s+/)[0];
  return `Hello${name ? ` ${name}` : ''}, thank you for using Nuventa Cloud at ${invite.school_name}. `
    + `We'd love to hear how it's working for you. It takes a minute:\n\n${linkFor(invite.token)}\n\n`
    + `Your review will appear on our website for other schools to see.`;
};

const rows = (res: any) => (Array.isArray(res) ? res : res?.results ?? []);

const Stars: React.FC<{ rating: number }> = ({ rating }) => (
  <span className="inline-flex gap-0.5" aria-label={`${rating} out of 5`}>
    {[1, 2, 3, 4, 5].map((n) => (
      <Star key={n} className={`w-3.5 h-3.5 ${n <= rating ? 'fill-amber-400 text-amber-400' : 'text-gray-300'}`} />
    ))}
  </span>
);

const InviteRow: React.FC<{ invite: Invite; onDeleted: (id: number) => void }> = ({ invite, onDeleted }) => {
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState('');

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(linkFor(invite.token));
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setError('Copy did not work here - select the link and copy it by hand.');
    }
  };

  const remove = async () => {
    if (!window.confirm(`Delete the unused feedback link for ${invite.school_name}? Anyone who has it will no longer be able to use it.`)) return;
    try {
      await api.delete(`/api/tenants/review-invites/${invite.id}/`);
      onDeleted(invite.id);
    } catch (err: any) {
      setError(err?.message || 'Could not delete the link.');
    }
  };

  return (
    <div className="bg-white rounded-xl border border-gray-200 p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-sm font-bold text-gray-900">{invite.school_name}</p>
          <p className="text-xs text-gray-500 mt-0.5">
            {invite.sent_to && `For ${invite.sent_to} · `}Made {new Date(invite.created_at).toLocaleDateString()}
          </p>
        </div>
        {invite.review ? (
          <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold px-2 py-0.5 rounded-full border bg-emerald-50 text-emerald-700 border-emerald-200">
            Reviewed <Stars rating={invite.review.rating} />
          </span>
        ) : (
          <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full border bg-gray-50 text-gray-600 border-gray-200">Waiting for review</span>
        )}
      </div>

      <p className="mt-2 text-xs font-mono text-gray-700 bg-gray-50 rounded-lg px-3 py-2 break-all select-all">{linkFor(invite.token)}</p>

      {!invite.review && (
        <div className="mt-3 flex flex-wrap gap-2">
          <button onClick={copy} className={smallBtn}>
            {copied ? <CheckCircle className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />} {copied ? 'Copied' : 'Copy link'}
          </button>
          <a href={`https://wa.me/?text=${encodeURIComponent(inviteMessage(invite))}`} target="_blank" rel="noopener noreferrer" className={smallBtn}>
            <MessageCircle className="w-3.5 h-3.5" /> WhatsApp
          </a>
          <a href={`mailto:?subject=${encodeURIComponent(`How is Nuventa Cloud working for ${invite.school_name}?`)}&body=${encodeURIComponent(inviteMessage(invite))}`} className={smallBtn}>
            <Mail className="w-3.5 h-3.5" /> Email
          </a>
          <button onClick={remove} className={`${smallBtn} text-gray-500`} aria-label="Delete link">
            <Trash2 className="w-3.5 h-3.5" />
          </button>
        </div>
      )}
      {error && <p className="mt-2 text-xs text-red-600">{error}</p>}
    </div>
  );
};

const ReviewRow: React.FC<{ review: Review; onSaved: (r: Review) => void }> = ({ review, onSaved }) => {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [editingName, setEditingName] = useState(false);
  const [name, setName] = useState(review.school_name);

  const saveName = async (ev: React.FormEvent) => {
    ev.preventDefault();
    if (!name.trim()) {
      setError("Enter the school's name.");
      return;
    }
    setSaving(true);
    setError('');
    try {
      onSaved(await api.patch(`/api/tenants/reviews/${review.id}/`, { school_name: name.trim() }));
      setEditingName(false);
    } catch (err: any) {
      setError(err?.response?.data?.school_name?.[0] || err?.message || 'Could not save.');
    } finally {
      setSaving(false);
    }
  };

  const toggle = async () => {
    setSaving(true);
    setError('');
    try {
      onSaved(await api.patch(`/api/tenants/reviews/${review.id}/`, { is_published: !review.is_published }));
    } catch (err: any) {
      setError(err?.message || 'Could not save.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className={`bg-white rounded-xl border p-4 ${review.is_published ? 'border-gray-200' : 'border-dashed border-gray-300 opacity-75'}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          {editingName ? (
            // Only the school it is credited to can change, never the review itself.
            <form onSubmit={saveName} className="flex flex-wrap items-center gap-2">
              <input className={`${inputCls} max-w-xs py-1.5`} value={name} autoFocus maxLength={200}
                onChange={(e) => { setName(e.target.value); setError(''); }} aria-label="School name shown on the review" />
              <button type="submit" disabled={saving} className={smallBtn}>
                {saving && <Loader2 className="w-3.5 h-3.5 animate-spin" />} Save
              </button>
              <button type="button" className={`${smallBtn} text-gray-500`}
                onClick={() => { setEditingName(false); setName(review.school_name); setError(''); }}>Cancel</button>
            </form>
          ) : (
            <div className="flex items-center gap-2">
              <p className="text-sm font-bold text-gray-900">{review.school_name}</p>
              <button onClick={() => setEditingName(true)} className="p-1 rounded text-gray-400 hover:text-gray-900"
                aria-label="Edit the school name shown on this review" title="Edit school name">
                <Pencil className="w-3.5 h-3.5" />
              </button>
              <Stars rating={review.rating} />
            </div>
          )}
          <p className="text-xs text-gray-500 mt-0.5">
            {[review.reviewer_name, review.reviewer_role, review.location].filter(Boolean).join(' · ')}
            {' · '}{new Date(review.created_at).toLocaleDateString()}
          </p>
        </div>
        <button onClick={toggle} disabled={saving} className={smallBtn}>
          {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" />
            : review.is_published ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
          {review.is_published ? 'Hide from homepage' : 'Show on homepage'}
        </button>
      </div>
      <p className="mt-3 text-sm text-gray-700 bg-gray-50 rounded-lg p-3 whitespace-pre-wrap">{review.comment}</p>
      {!review.is_published && <p className="mt-2 text-xs text-gray-500">Hidden: not on the homepage.</p>}
      {error && <p className="mt-2 text-xs text-red-600">{error}</p>}
    </div>
  );
};

const ReviewsPanel: React.FC = () => {
  const [invites, setInvites] = useState<Invite[]>([]);
  const [reviews, setReviews] = useState<Review[]>([]);
  const [tenants, setTenants] = useState<TenantOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [tenantId, setTenantId] = useState('');
  const [schoolName, setSchoolName] = useState('');
  const [sentTo, setSentTo] = useState('');
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [inv, rev] = await Promise.all([
        api.get('/api/tenants/review-invites/', { page_size: '200' }),
        api.get('/api/tenants/reviews/', { page_size: '200' }),
      ]);
      setInvites(rows(inv));
      setReviews(rows(rev));
    } catch (err: any) {
      setError(err?.message || 'Failed to load reviews.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    api.get('/api/tenants/list/', { page_size: '500' })
      .then((res: any) => setTenants(
        rows(res).map((t: any) => ({ id: String(t.id), name: t.name }))
          .sort((a: TenantOption, b: TenantOption) => a.name.localeCompare(b.name)),
      ))
      .catch(() => setTenants([]));
  }, []);

  const create = async (ev: React.FormEvent) => {
    ev.preventDefault();
    if (!tenantId && !schoolName.trim()) {
      setCreateError("Choose a school or type the school's name.");
      return;
    }
    setCreating(true);
    setCreateError('');
    try {
      const made: Invite = await api.post('/api/tenants/review-invites/', {
        tenant: tenantId || null, school_name: schoolName.trim(), sent_to: sentTo.trim(),
      });
      setInvites((xs) => [made, ...xs]);
      setTenantId('');
      setSchoolName('');
      setSentTo('');
    } catch (err: any) {
      const data = err?.response?.data;
      setCreateError(data?.school_name?.[0] || err?.message || 'Could not make the link.');
    } finally {
      setCreating(false);
    }
  };

  const published = reviews.filter((r) => r.is_published);
  const average = published.length ? published.reduce((s, r) => s + r.rating, 0) / published.length : null;

  return (
    <div className="space-y-6">
      <form onSubmit={create} className="bg-white rounded-xl border border-gray-200 p-4 sm:p-5 space-y-3">
        <div>
          <h3 className="flex items-center gap-1.5 text-sm font-bold text-gray-900"><Link2 className="w-4 h-4" /> New feedback link</h3>
          <p className="text-xs text-gray-500 mt-0.5">
            Make a link for one school and send it to their admin. They rate us and write a few words, and it appears in the
            Reviews section of the homepage. Each link takes one review.
          </p>
        </div>
        <div className="grid sm:grid-cols-[1fr_1fr_1fr_auto] gap-2 items-start">
          <select className={inputCls} value={tenantId} aria-label="School on the platform"
            onChange={(e) => { setTenantId(e.target.value); setCreateError(''); }}>
            <option value="">School on the platform…</option>
            {tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          </select>
          <input className={inputCls} value={schoolName} onChange={(e) => { setSchoolName(e.target.value); setCreateError(''); }}
            placeholder={tenantId ? 'Name to show (optional)' : 'or type the school name'} aria-label="School name" />
          <input className={inputCls} value={sentTo} onChange={(e) => setSentTo(e.target.value)}
            placeholder="Sending to, e.g. Mrs Bello (optional)" aria-label="Sending to" />
          <button type="submit" disabled={creating}
            className="px-4 py-2 rounded-lg bg-black text-white text-sm font-semibold disabled:opacity-40 inline-flex items-center justify-center gap-1.5">
            {creating && <Loader2 className="w-3.5 h-3.5 animate-spin" />} Make link
          </button>
        </div>
        {createError && <p className="text-xs text-red-600">{createError}</p>}
      </form>

      {error && (
        <div className="flex items-start gap-2.5 bg-white border border-gray-200 rounded-xl p-4 text-sm text-gray-800">
          <AlertCircle className="w-4 h-4 mt-0.5 shrink-0 text-gray-500" />
          <p>{error}</p>
        </div>
      )}

      {loading ? (
        <div className="flex items-center justify-center py-16"><Loader2 className="w-6 h-6 text-gray-400 animate-spin" /></div>
      ) : (
        <div className="grid lg:grid-cols-2 gap-6 items-start">
          <section className="space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-gray-900">Reviews ({reviews.length})</h3>
              <div className="flex items-center gap-2">
                {average !== null && (
                  <span className="inline-flex items-center gap-1 text-xs text-gray-600">
                    <Star className="w-3.5 h-3.5 fill-amber-400 text-amber-400" /> {average.toFixed(1)} on the homepage
                  </span>
                )}
                <button onClick={load} className="p-1.5 rounded-lg border border-gray-200 bg-white text-gray-600 hover:text-black" aria-label="Refresh">
                  <RefreshCw className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
            {reviews.length === 0 ? (
              <div className="bg-white rounded-xl border border-gray-200 p-8 text-center">
                <p className="text-sm font-semibold text-gray-900">No reviews yet</p>
                <p className="text-xs text-gray-500 mt-1">Reviews appear here as schools send them from their links.</p>
              </div>
            ) : reviews.map((r) => (
              <ReviewRow key={r.id} review={r} onSaved={(saved) => {
                setReviews((rs) => rs.map((x) => (x.id === saved.id ? saved : x)));
                setInvites((xs) => xs.map((i) => (i.review?.id === saved.id ? { ...i, review: { ...i.review, is_published: saved.is_published } } : i)));
              }} />
            ))}
          </section>

          <section className="space-y-3">
            <h3 className="text-sm font-bold text-gray-900">Feedback links ({invites.length})</h3>
            {invites.length === 0 ? (
              <div className="bg-white rounded-xl border border-gray-200 p-8 text-center">
                <p className="text-sm font-semibold text-gray-900">No links yet</p>
                <p className="text-xs text-gray-500 mt-1">Make one above and send it to a school.</p>
              </div>
            ) : invites.map((i) => (
              <InviteRow key={i.id} invite={i} onDeleted={(id) => setInvites((xs) => xs.filter((x) => x.id !== id))} />
            ))}
          </section>
        </div>
      )}
    </div>
  );
};

export default ReviewsPanel;
