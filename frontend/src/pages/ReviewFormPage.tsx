import React, { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { CheckCircle2, Loader2, Star } from 'lucide-react';
import api from '@/services/api';

/**
 * /review/:token - the feedback link the platform team sends a school. The
 * school rates Nuventa Cloud and says why; once sent, the review shows in the
 * reviews section of the homepage. Each link takes one review.
 */

interface Invite { school_name: string; logo: string | null; submitted: boolean; }

interface FormState {
  reviewer_name: string;
  reviewer_role: string;
  location: string;
  rating: number;
  comment: string;
  consent: boolean;
  website: string; // honeypot
}

type Errors = Partial<Record<keyof FormState | 'form', string>>;

const ROLES = ['Proprietor / Director', 'Principal / Head teacher', 'School administrator', 'Bursar', 'Teacher', 'Other'];
const RATING_WORDS = ['', 'Poor', 'Fair', 'Good', 'Very good', 'Excellent'];

const inputCls = (hasError: boolean) =>
  `w-full px-3 py-2.5 rounded-lg border text-sm bg-white dark:bg-gray-800 text-gray-900 dark:text-white placeholder:text-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 ${
    hasError ? 'border-red-500' : 'border-gray-300 dark:border-gray-700'
  }`;

const Shell: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <main className="min-h-screen bg-gray-50 dark:bg-gray-950">
    <section className="bg-gray-900 pt-28 pb-20">
      <div className="max-w-2xl mx-auto px-4 sm:px-6">
        <p className="text-xs font-semibold text-blue-300 tracking-widest uppercase mb-3">Your feedback</p>
        <h1 className="text-3xl sm:text-4xl font-semibold text-white">How is Nuventa Cloud working for your school?</h1>
        <p className="mt-3 text-base text-gray-300">
          It takes a minute. Your review helps other schools decide, and tells us what to improve.
        </p>
      </div>
    </section>
    <section className="max-w-2xl mx-auto px-4 sm:px-6 -mt-12 pb-16">
      <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 p-5 sm:p-8 shadow-sm">
        {children}
      </div>
    </section>
  </main>
);

const Message: React.FC<{ title: string; body: string }> = ({ title, body }) => (
  <div role="status" className="text-center py-8">
    <CheckCircle2 className="w-12 h-12 text-green-600 mx-auto mb-4" aria-hidden="true" />
    <h2 className="text-xl font-semibold text-gray-900 dark:text-white">{title}</h2>
    <p className="mt-2 text-sm text-gray-600 dark:text-gray-400">{body}</p>
    <Link to="/#reviews" className="inline-block mt-6 text-sm font-semibold text-blue-600 dark:text-blue-400 hover:underline">
      See what schools are saying
    </Link>
  </div>
);

const ReviewFormPage: React.FC = () => {
  const { token = '' } = useParams();
  const [invite, setInvite] = useState<Invite | null>(null);
  const [loadError, setLoadError] = useState('');
  const [form, setForm] = useState<FormState>({
    reviewer_name: '', reviewer_role: '', location: '', rating: 0, comment: '', consent: true, website: '',
  });
  const [hover, setHover] = useState(0);
  const [errors, setErrors] = useState<Errors>({});
  const [submitting, setSubmitting] = useState(false);
  const [done, setDone] = useState(false);

  useEffect(() => {
    api.get(`/api/tenants/public/review-form/${encodeURIComponent(token)}/`)
      .then((res: Invite) => setInvite(res))
      .catch((err: any) => setLoadError(
        err?.response?.status === 404
          ? 'This feedback link is not valid. Check that the whole link was copied, or ask us for a new one.'
          : 'We could not open this feedback link. Check your connection and refresh the page.',
      ));
  }, [token]);

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => {
    setForm((f) => ({ ...f, [key]: value }));
    if (errors[key]) setErrors((e) => ({ ...e, [key]: undefined }));
  };

  const onSubmit = async (ev: React.FormEvent) => {
    ev.preventDefault();
    const found: Errors = {};
    if (!form.rating) found.rating = 'Choose a rating from 1 to 5 stars.';
    if (!form.reviewer_name.trim()) found.reviewer_name = 'Enter your name.';
    if (form.comment.trim().length < 10) found.comment = 'Tell us a little more - a sentence or two is plenty.';
    if (!form.consent) found.consent = 'Tick the box to let us show your review on our website.';
    setErrors(found);
    if (Object.keys(found).length) return;

    setSubmitting(true);
    try {
      await api.post(`/api/tenants/public/review-form/${encodeURIComponent(token)}/`, form);
      setDone(true);
      window.scrollTo({ top: 0, behavior: 'smooth' });
    } catch (err: any) {
      const status = err?.response?.status;
      const data = err?.response?.data;
      if (status === 409) {
        setInvite((i) => (i ? { ...i, submitted: true } : i));
      } else if (status === 400 && data && typeof data === 'object') {
        const fieldErrors: Errors = {};
        for (const [k, v] of Object.entries(data)) {
          fieldErrors[(k in form ? k : 'form') as keyof Errors] = Array.isArray(v) ? String(v[0]) : String(v);
        }
        setErrors(fieldErrors);
      } else if (status === 429) {
        setErrors({ form: 'Too many attempts from this connection. Please try again in an hour.' });
      } else {
        setErrors({ form: 'We could not send your review. Check your connection and try again.' });
      }
    } finally {
      setSubmitting(false);
    }
  };

  if (loadError) {
    return <Shell><p role="alert" className="text-sm text-gray-700 dark:text-gray-300 text-center py-8">{loadError}</p></Shell>;
  }
  if (!invite) {
    return <Shell><div className="flex justify-center py-12"><Loader2 className="w-6 h-6 text-gray-400 animate-spin" /></div></Shell>;
  }
  if (done) {
    return <Shell><Message title="Thank you!" body={`Your review for ${invite.school_name} is now on our website. We really appreciate it.`} /></Shell>;
  }
  if (invite.submitted) {
    return <Shell><Message title="Review already received" body={`A review has already been sent from this link for ${invite.school_name}. Thank you!`} /></Shell>;
  }

  const shown = hover || form.rating;

  return (
    <Shell>
      <form onSubmit={onSubmit} noValidate className="space-y-5">
        <div className="flex items-center gap-3">
          {invite.logo && (
            <img src={invite.logo} alt="" className="w-12 h-12 object-contain rounded-lg border border-gray-200 dark:border-gray-700 bg-white p-1" />
          )}
          <div>
            <p className="text-xs text-gray-500 dark:text-gray-400">Review for</p>
            <p className="text-base font-semibold text-gray-900 dark:text-white">{invite.school_name}</p>
          </div>
        </div>

        <fieldset>
          <legend className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1.5">Your rating</legend>
          <div className="flex items-center gap-1" onMouseLeave={() => setHover(0)}>
            {[1, 2, 3, 4, 5].map((n) => (
              <button
                key={n}
                type="button"
                onClick={() => set('rating', n)}
                onMouseEnter={() => setHover(n)}
                aria-label={`${n} star${n > 1 ? 's' : ''}, ${RATING_WORDS[n]}`}
                aria-pressed={form.rating === n}
                className="p-1 rounded focus:outline-none focus:ring-2 focus:ring-blue-500"
              >
                <Star className={`w-8 h-8 transition-colors ${n <= shown ? 'fill-amber-400 text-amber-400' : 'text-gray-300 dark:text-gray-600'}`} />
              </button>
            ))}
            <span className="ml-2 text-sm text-gray-600 dark:text-gray-400 min-w-[5rem]">{RATING_WORDS[shown]}</span>
          </div>
          {errors.rating && <p className="mt-1 text-xs text-red-600 dark:text-red-400">{errors.rating}</p>}
        </fieldset>

        <div>
          <label htmlFor="review-comment" className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1.5">
            What has Nuventa Cloud changed for your school?
          </label>
          <textarea
            id="review-comment" rows={5} maxLength={1500} value={form.comment}
            onChange={(e) => set('comment', e.target.value)}
            placeholder="e.g. Results that used to take a week now go out the day after exams, and parents can check them on their phones."
            className={inputCls(!!errors.comment)}
          />
          {errors.comment && <p className="mt-1 text-xs text-red-600 dark:text-red-400">{errors.comment}</p>}
        </div>

        <div className="grid sm:grid-cols-2 gap-4">
          <div>
            <label htmlFor="review-name" className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1.5">Your name</label>
            <input id="review-name" value={form.reviewer_name} maxLength={120}
              onChange={(e) => set('reviewer_name', e.target.value)} className={inputCls(!!errors.reviewer_name)} />
            {errors.reviewer_name && <p className="mt-1 text-xs text-red-600 dark:text-red-400">{errors.reviewer_name}</p>}
          </div>
          <div>
            <label htmlFor="review-role" className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1.5">
              Your role <span className="font-normal text-gray-400">(optional)</span>
            </label>
            <select id="review-role" value={form.reviewer_role} onChange={(e) => set('reviewer_role', e.target.value)} className={inputCls(false)}>
              <option value="">Choose…</option>
              {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
            </select>
          </div>
        </div>

        <div>
          <label htmlFor="review-location" className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1.5">
            Town or city <span className="font-normal text-gray-400">(optional)</span>
          </label>
          <input id="review-location" value={form.location} maxLength={120} placeholder="e.g. Gwarinpa, Abuja"
            onChange={(e) => set('location', e.target.value)} className={inputCls(false)} />
        </div>

        {/* Hidden from people; bots fill it in. */}
        <input type="text" name="website" tabIndex={-1} autoComplete="off" aria-hidden="true"
          value={form.website} onChange={(e) => set('website', e.target.value)}
          className="absolute -left-[9999px] w-px h-px opacity-0" />

        <div>
          <label className="flex items-start gap-2 text-sm text-gray-700 dark:text-gray-300">
            <input type="checkbox" checked={form.consent} onChange={(e) => set('consent', e.target.checked)}
              className="mt-0.5 w-4 h-4 rounded border-gray-300" />
            Nuventa Cloud may show this review, my name, role and school on its website.
          </label>
          {errors.consent && <p className="mt-1 text-xs text-red-600 dark:text-red-400">{errors.consent}</p>}
        </div>

        {errors.form && <p role="alert" className="text-sm text-red-600 dark:text-red-400">{errors.form}</p>}

        <button type="submit" disabled={submitting}
          className="w-full sm:w-auto inline-flex items-center justify-center gap-2 px-6 py-3 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold disabled:opacity-60">
          {submitting && <Loader2 className="w-4 h-4 animate-spin" />} Send review
        </button>
      </form>
    </Shell>
  );
};

export default ReviewFormPage;
