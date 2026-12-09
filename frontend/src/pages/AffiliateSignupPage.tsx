import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { Loader2, MailCheck } from 'lucide-react';
import api from '@/services/api';

/**
 * /affiliate - the "Earn with us" page. Someone who wants to refer schools to
 * Nuventa Cloud applies here; the backend makes them an affiliate (marketer)
 * account and emails a link to /affiliate/verify, which activates it.
 */

interface FormState {
  first_name: string;
  last_name: string;
  email: string;
  phone: string;
  location: string;
  how_they_promote: string;
  password: string;
  agree_to_terms: boolean;
  website: string; // honeypot
}

type Errors = Partial<Record<keyof FormState | 'form', string>>;

const inputCls = (hasError: boolean) =>
  `w-full px-3 py-2.5 rounded-lg border text-sm bg-white dark:bg-gray-800 text-gray-900 dark:text-white placeholder:text-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 ${
    hasError ? 'border-red-500' : 'border-gray-300 dark:border-gray-700'
  }`;

const STEPS = [
  { title: 'Apply', body: 'Fill in this form and confirm your email.' },
  { title: 'Share your link', body: 'You get a referral link to send to school owners and proprietors.' },
  { title: 'Earn', body: 'When a school signs up through your link, it is credited to you.' },
];

export const AffiliateShell: React.FC<{ children: React.ReactNode; intro?: boolean }> = ({ children, intro = false }) => (
  <main className="min-h-screen bg-gray-50 dark:bg-gray-950">
    <section className="bg-gray-900 pt-28 pb-20">
      <div className="max-w-2xl mx-auto px-4 sm:px-6">
        <p className="text-xs font-semibold text-blue-300 tracking-widest uppercase mb-3">Earn with us</p>
        <h1 className="text-3xl sm:text-4xl font-semibold text-white">Refer schools to Nuventa Cloud and earn</h1>
        {intro && (
          <p className="mt-3 text-base text-gray-300">
            Know school owners, proprietors or administrators? Introduce them to Nuventa Cloud and earn for every school that joins.
          </p>
        )}
      </div>
    </section>
    <section className="max-w-2xl mx-auto px-4 sm:px-6 -mt-12 pb-16">
      <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 p-5 sm:p-8 shadow-sm">
        {children}
      </div>
    </section>
  </main>
);

const Field: React.FC<{ id: string; label: string; optional?: boolean; error?: string; children: React.ReactNode }> = ({
  id, label, optional, error, children,
}) => (
  <div>
    <label htmlFor={id} className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1.5">
      {label} {optional && <span className="font-normal text-gray-400">(optional)</span>}
    </label>
    {children}
    {error && <p className="mt-1 text-xs text-red-600 dark:text-red-400">{error}</p>}
  </div>
);

export const ResendLink: React.FC<{ email: string }> = ({ email }) => {
  const [state, setState] = useState<'idle' | 'sending' | 'sent' | 'error'>('idle');
  const [errorText, setErrorText] = useState('That did not work. Try again in a few minutes.');
  const resend = async () => {
    setState('sending');
    try {
      await api.post('/api/tenants/public/affiliates/resend/', { email });
      setState('sent');
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      setErrorText(typeof detail === 'string' && detail ? detail : 'That did not work. Try again in a few minutes.');
      setState('error');
    }
  };
  if (state === 'sent') return <p className="text-sm text-green-700 dark:text-green-400">We sent a new link. Check your inbox and spam folder.</p>;
  return (
    <p className="text-sm text-gray-600 dark:text-gray-400">
      No email?{' '}
      <button type="button" onClick={resend} disabled={state === 'sending'}
        className="font-semibold text-blue-600 dark:text-blue-400 hover:underline disabled:opacity-60">
        {state === 'sending' ? 'Sending…' : 'Send it again'}
      </button>
      {state === 'error' && <span className="block mt-1 text-red-600 dark:text-red-400">{errorText}</span>}
    </p>
  );
};

const AffiliateSignupPage: React.FC = () => {
  const [form, setForm] = useState<FormState>({
    first_name: '', last_name: '', email: '', phone: '', location: '', how_they_promote: '',
    password: '', agree_to_terms: false, website: '',
  });
  const [errors, setErrors] = useState<Errors>({});
  const [submitting, setSubmitting] = useState(false);
  const [done, setDone] = useState<{ email: string; sent: boolean } | null>(null);

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => {
    setForm((f) => ({ ...f, [key]: value }));
    if (errors[key]) setErrors((e) => ({ ...e, [key]: undefined }));
  };

  const onSubmit = async (ev: React.FormEvent) => {
    ev.preventDefault();
    const found: Errors = {};
    if (!form.first_name.trim()) found.first_name = 'Enter your first name.';
    if (!form.last_name.trim()) found.last_name = 'Enter your last name.';
    if (!/^\S+@\S+\.\S+$/.test(form.email.trim())) found.email = 'Enter a valid email address.';
    if ((form.phone.match(/\d/g) || []).length < 7) found.phone = 'Enter a phone number we can reach you on.';
    if (form.password.length < 8) found.password = 'Use at least 8 characters.';
    if (!form.agree_to_terms) found.agree_to_terms = 'Tick the box to agree to the affiliate terms.';
    setErrors(found);
    if (Object.keys(found).length) return;

    setSubmitting(true);
    try {
      const res: { email: string; email_sent: boolean } = await api.post('/api/tenants/public/affiliates/apply/', form);
      setDone({ email: res.email || form.email.trim(), sent: res.email_sent !== false });
      window.scrollTo({ top: 0, behavior: 'smooth' });
    } catch (err: any) {
      const status = err?.response?.status;
      const data = err?.response?.data;
      if (status === 400 && data && typeof data === 'object') {
        const fieldErrors: Errors = {};
        for (const [k, v] of Object.entries(data)) {
          fieldErrors[(k in form ? k : 'form') as keyof Errors] = Array.isArray(v) ? String(v[0]) : String(v);
        }
        setErrors(fieldErrors);
      } else if (status === 429) {
        setErrors({ form: 'Too many attempts from this connection. Please try again in an hour.' });
      } else {
        setErrors({ form: 'We could not send your application. Check your connection and try again.' });
      }
    } finally {
      setSubmitting(false);
    }
  };

  if (done) {
    return (
      <AffiliateShell>
        <div role="status" className="text-center py-6 space-y-4">
          <MailCheck className="w-12 h-12 text-blue-600 mx-auto" aria-hidden="true" />
          <h2 className="text-xl font-semibold text-gray-900 dark:text-white">Confirm your email</h2>
          {done.sent ? (
            <p className="text-sm text-gray-600 dark:text-gray-400">
              We sent a link to <b className="text-gray-900 dark:text-white">{done.email}</b>. Open it to activate your affiliate
              account. It works for 24 hours.
            </p>
          ) : (
            <p className="text-sm text-gray-600 dark:text-gray-400">
              Your application is saved, but we could not send the email to <b className="text-gray-900 dark:text-white">{done.email}</b> just
              now. Try sending it again in a few minutes. If it still does not arrive, contact us and we will activate your account.
            </p>
          )}
          <ResendLink email={done.email} />
        </div>
      </AffiliateShell>
    );
  }

  return (
    <AffiliateShell intro>
      <ol className="grid sm:grid-cols-3 gap-3 mb-8">
        {STEPS.map((s, i) => (
          <li key={s.title} className="rounded-lg bg-gray-50 dark:bg-gray-800/60 p-3">
            <p className="text-xs font-semibold text-blue-600 dark:text-blue-400">Step {i + 1}</p>
            <p className="text-sm font-semibold text-gray-900 dark:text-white">{s.title}</p>
            <p className="mt-1 text-xs text-gray-600 dark:text-gray-400">{s.body}</p>
          </li>
        ))}
      </ol>

      <form onSubmit={onSubmit} noValidate className="space-y-5">
        <div className="grid sm:grid-cols-2 gap-4">
          <Field id="aff-first" label="First name" error={errors.first_name}>
            <input id="aff-first" value={form.first_name} maxLength={150} autoComplete="given-name"
              onChange={(e) => set('first_name', e.target.value)} className={inputCls(!!errors.first_name)} />
          </Field>
          <Field id="aff-last" label="Last name" error={errors.last_name}>
            <input id="aff-last" value={form.last_name} maxLength={150} autoComplete="family-name"
              onChange={(e) => set('last_name', e.target.value)} className={inputCls(!!errors.last_name)} />
          </Field>
        </div>

        <div className="grid sm:grid-cols-2 gap-4">
          <Field id="aff-email" label="Email" error={errors.email}>
            <input id="aff-email" type="email" value={form.email} maxLength={254} autoComplete="email"
              onChange={(e) => set('email', e.target.value)} className={inputCls(!!errors.email)} />
          </Field>
          <Field id="aff-phone" label="Phone (WhatsApp if you have it)" error={errors.phone}>
            <input id="aff-phone" type="tel" value={form.phone} maxLength={30} autoComplete="tel" placeholder="e.g. 0803 000 0000"
              onChange={(e) => set('phone', e.target.value)} className={inputCls(!!errors.phone)} />
          </Field>
        </div>

        <Field id="aff-location" label="Town or state" optional error={errors.location}>
          <input id="aff-location" value={form.location} maxLength={120} placeholder="e.g. Ikeja, Lagos"
            onChange={(e) => set('location', e.target.value)} className={inputCls(!!errors.location)} />
        </Field>

        <Field id="aff-how" label="How will you reach schools?" optional error={errors.how_they_promote}>
          <textarea id="aff-how" rows={3} value={form.how_they_promote} maxLength={1000}
            placeholder="e.g. I supply books to private schools in my area, or I know proprietors in my church."
            onChange={(e) => set('how_they_promote', e.target.value)} className={inputCls(!!errors.how_they_promote)} />
        </Field>

        <Field id="aff-password" label="Choose a password" error={errors.password}>
          <input id="aff-password" type="password" value={form.password} maxLength={128} autoComplete="new-password"
            onChange={(e) => set('password', e.target.value)} className={inputCls(!!errors.password)} />
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">At least 8 characters. You will use it to sign in and see your referrals.</p>
        </Field>

        {/* Hidden from people; bots fill it in. */}
        <input type="text" name="website" tabIndex={-1} autoComplete="off" aria-hidden="true"
          value={form.website} onChange={(e) => set('website', e.target.value)}
          className="absolute -left-[9999px] w-px h-px opacity-0" />

        <div>
          <label className="flex items-start gap-2 text-sm text-gray-700 dark:text-gray-300">
            <input type="checkbox" checked={form.agree_to_terms} onChange={(e) => set('agree_to_terms', e.target.checked)}
              className="mt-0.5 w-4 h-4 rounded border-gray-300" />
            I will describe Nuventa Cloud honestly and agree that Nuventa Cloud may contact me about this application.
          </label>
          {errors.agree_to_terms && <p className="mt-1 text-xs text-red-600 dark:text-red-400">{errors.agree_to_terms}</p>}
        </div>

        {errors.form && <p role="alert" className="text-sm text-red-600 dark:text-red-400">{errors.form}</p>}

        <button type="submit" disabled={submitting}
          className="w-full sm:w-auto inline-flex items-center justify-center gap-2 px-6 py-3 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold disabled:opacity-60">
          {submitting && <Loader2 className="w-4 h-4 animate-spin" />} Apply
        </button>

        <p className="text-sm text-gray-600 dark:text-gray-400">
          Already an affiliate? <Link to="/platform-admin/login" className="font-semibold text-blue-600 dark:text-blue-400 hover:underline">Sign in</Link>
        </p>
      </form>
    </AffiliateShell>
  );
};

export default AffiliateSignupPage;
