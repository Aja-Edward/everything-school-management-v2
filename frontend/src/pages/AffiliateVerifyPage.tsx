import React, { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { CheckCircle2, Copy, Loader2 } from 'lucide-react';
import api from '@/services/api';
import { AffiliateShell, ResendLink } from './AffiliateSignupPage';

/**
 * /affiliate/verify?email=...&code=... - where the affiliate verification
 * email links to. Confirms the code (which activates the account) and shows
 * the affiliate their referral link. A code can also be typed in by hand.
 */

type State =
  | { kind: 'form' }
  | { kind: 'checking' }
  | { kind: 'verified'; firstName: string; referralCode: string }
  | { kind: 'already' }
  | { kind: 'error'; message: string };

const AffiliateVerifyPage: React.FC = () => {
  const [params] = useSearchParams();
  const [email, setEmail] = useState(params.get('email') || '');
  const [code, setCode] = useState(params.get('code') || '');
  const [state, setState] = useState<State>({ kind: params.get('code') ? 'checking' : 'form' });
  const [copied, setCopied] = useState(false);
  const started = useRef(false);

  const verify = async (e: string, c: string) => {
    setState({ kind: 'checking' });
    try {
      const res: { already_verified?: boolean; first_name?: string; referral_code?: string } =
        await api.post('/api/tenants/public/affiliates/verify/', { email: e.trim(), code: c.trim() });
      if (res.already_verified) setState({ kind: 'already' });
      else setState({ kind: 'verified', firstName: res.first_name || '', referralCode: res.referral_code || '' });
    } catch (err: any) {
      const status = err?.response?.status;
      setState({
        kind: 'error',
        message: status === 429
          ? 'Too many attempts. Wait a few minutes and try again.'
          : err?.response?.data?.detail || 'We could not confirm your email. Check your connection and try again.',
      });
    }
  };

  // Opened from the email: confirm straight away, once.
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const e = params.get('email');
    const c = params.get('code');
    if (e && c) verify(e, c);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (state.kind === 'checking') {
    return (
      <AffiliateShell>
        <div role="status" className="flex flex-col items-center gap-3 py-10 text-sm text-gray-600 dark:text-gray-400">
          <Loader2 className="w-6 h-6 animate-spin" aria-hidden="true" /> Confirming your email…
        </div>
      </AffiliateShell>
    );
  }

  if (state.kind === 'verified' || state.kind === 'already') {
    const link = state.kind === 'verified' && state.referralCode
      ? `${window.location.origin}/onboarding/register?ref=${encodeURIComponent(state.referralCode)}`
      : '';
    const copy = async () => {
      try {
        await navigator.clipboard.writeText(link);
        setCopied(true);
      } catch {
        setCopied(false);
      }
    };
    return (
      <AffiliateShell>
        <div role="status" className="text-center py-6 space-y-4">
          <CheckCircle2 className="w-12 h-12 text-green-600 mx-auto" aria-hidden="true" />
          <h2 className="text-xl font-semibold text-gray-900 dark:text-white">
            {state.kind === 'verified'
              ? `Welcome to Nuventa Cloud${state.firstName ? `, ${state.firstName}` : ''}!`
              : 'Your email is already confirmed'}
          </h2>
          <p className="text-sm text-gray-600 dark:text-gray-400">
            Your affiliate account is active. Sign in any time to see the schools you have referred.
          </p>
          {link && (
            <div className="text-left">
              <p className="text-sm font-medium text-gray-700 dark:text-gray-300 mb-1.5">Your referral link</p>
              <div className="flex gap-2">
                <input readOnly value={link} aria-label="Your referral link"
                  className="flex-1 min-w-0 px-3 py-2.5 rounded-lg border border-gray-300 dark:border-gray-700 bg-gray-50 dark:bg-gray-800 text-sm text-gray-900 dark:text-white" />
                <button type="button" onClick={copy}
                  className="inline-flex items-center gap-1.5 px-3 py-2.5 rounded-lg border border-gray-300 dark:border-gray-700 text-sm font-medium text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:hover:bg-gray-800">
                  <Copy className="w-4 h-4" aria-hidden="true" /> {copied ? 'Copied' : 'Copy'}
                </button>
              </div>
              <p className="mt-1.5 text-xs text-gray-500 dark:text-gray-400">
                Send it to school owners. A school that registers through it is credited to you.
              </p>
            </div>
          )}
          <Link to="/platform-admin/login"
            className="inline-block px-6 py-3 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold">
            Sign in
          </Link>
        </div>
      </AffiliateShell>
    );
  }

  return (
    <AffiliateShell>
      <form
        onSubmit={(ev) => { ev.preventDefault(); if (email.trim() && code.trim()) verify(email, code); }}
        className="space-y-5"
      >
        <div>
          <h2 className="text-xl font-semibold text-gray-900 dark:text-white">Confirm your email</h2>
          <p className="mt-1 text-sm text-gray-600 dark:text-gray-400">
            Enter the email you applied with and the 6-digit code from the email we sent you.
          </p>
        </div>
        {state.kind === 'error' && <p role="alert" className="text-sm text-red-600 dark:text-red-400">{state.message}</p>}
        <div>
          <label htmlFor="verify-email" className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1.5">Email</label>
          <input id="verify-email" type="email" value={email} autoComplete="email" onChange={(e) => setEmail(e.target.value)}
            className="w-full px-3 py-2.5 rounded-lg border border-gray-300 dark:border-gray-700 text-sm bg-white dark:bg-gray-800 text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500" />
        </div>
        <div>
          <label htmlFor="verify-code" className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1.5">Code</label>
          <input id="verify-code" inputMode="numeric" maxLength={6} value={code} autoComplete="one-time-code"
            onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))}
            className="w-full px-3 py-2.5 rounded-lg border border-gray-300 dark:border-gray-700 text-sm tracking-[0.3em] bg-white dark:bg-gray-800 text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500" />
        </div>
        <button type="submit" disabled={!email.trim() || code.trim().length !== 6}
          className="w-full sm:w-auto px-6 py-3 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold disabled:opacity-60">
          Confirm
        </button>
        {email.trim() && <ResendLink email={email.trim()} />}
      </form>
    </AffiliateShell>
  );
};

export default AffiliateVerifyPage;
