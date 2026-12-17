import React, { useEffect, useState } from 'react';
import { Star } from 'lucide-react';
import api from '@/services/api';

/**
 * "What schools say" on the homepage: the reviews schools left through the
 * feedback links the platform team sends them (GET /api/tenants/public/reviews/).
 * Hidden until there is at least one, so the page never shows an empty box.
 */

interface Review {
  id: number;
  school_name: string;
  reviewer_name: string;
  reviewer_role: string;
  location: string;
  rating: number;
  comment: string;
  logo: string | null;
}

interface ReviewsResponse { count: number; average: number | null; results: Review[]; }

// Long reviews are cut here with a "Read more" so the cards stay even.
const CLAMP_AT = 260;
const PAGE = 6;

const Stars: React.FC<{ rating: number; size?: string }> = ({ rating, size = 'w-4 h-4' }) => (
  <span className="inline-flex gap-0.5" role="img" aria-label={`${rating} out of 5 stars`}>
    {[1, 2, 3, 4, 5].map((n) => (
      <Star key={n} aria-hidden="true"
        className={`${size} ${n <= Math.round(rating) ? 'fill-amber-400 text-amber-400' : 'text-gray-300 dark:text-gray-600'}`} />
    ))}
  </span>
);

const initials = (name: string) =>
  name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]?.toUpperCase()).join('');

const Card: React.FC<{ review: Review }> = ({ review }) => {
  const [open, setOpen] = useState(false);
  const long = review.comment.length > CLAMP_AT;
  const text = long && !open ? `${review.comment.slice(0, CLAMP_AT).trimEnd()}…` : review.comment;
  const byline = [review.reviewer_role, review.location].filter(Boolean).join(' · ');

  return (
    <figure className="flex flex-col h-full bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 p-6">
      {/* The school first, with its rating under it: who is vouching shows at a glance. */}
      <div className="flex items-center gap-3">
        {review.logo ? (
          <img src={review.logo} alt="" loading="lazy" className="w-11 h-11 shrink-0 rounded-full object-contain bg-white border border-gray-200 dark:border-gray-700 p-0.5" />
        ) : (
          <span aria-hidden="true" className="w-11 h-11 shrink-0 rounded-full bg-blue-50 dark:bg-blue-950 text-blue-700 dark:text-blue-300 text-sm font-semibold flex items-center justify-center">
            {initials(review.school_name)}
          </span>
        )}
        <div className="min-w-0">
          <p className="text-sm font-semibold text-gray-900 dark:text-white leading-snug">{review.school_name}</p>
          <div className="mt-1"><Stars rating={review.rating} /></div>
        </div>
      </div>
      <blockquote className="mt-4 flex-1 text-sm leading-relaxed text-gray-700 dark:text-gray-300 whitespace-pre-line">
        “{text}”
        {long && (
          <button onClick={() => setOpen((o) => !o)} className="ml-1 text-blue-600 dark:text-blue-400 font-medium hover:underline">
            {open ? 'Show less' : 'Read more'}
          </button>
        )}
      </blockquote>
      <figcaption className="mt-5 pt-4 border-t border-gray-100 dark:border-gray-800">
        <p className="text-sm font-semibold text-gray-900 dark:text-white truncate">{review.reviewer_name}</p>
        {byline && <p className="text-xs text-gray-500 dark:text-gray-400 truncate">{byline}</p>}
      </figcaption>
    </figure>
  );
};

const Reviews: React.FC = () => {
  const [data, setData] = useState<ReviewsResponse | null>(null);
  const [shown, setShown] = useState(PAGE);

  useEffect(() => {
    api.get('/api/tenants/public/reviews/')
      .then((res: ReviewsResponse) => setData(res && Array.isArray(res.results) ? res : null))
      .catch(() => setData(null));
  }, []);

  if (!data || data.results.length === 0) return null;

  return (
    <section id="reviews" className="bg-gray-50 dark:bg-gray-950 py-20 scroll-mt-20" aria-labelledby="reviews-title">
      <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="text-center max-w-2xl mx-auto">
          <p className="text-xs font-semibold text-blue-600 dark:text-blue-400 tracking-widest uppercase mb-3">Reviews</p>
          <h2 id="reviews-title" className="text-3xl sm:text-4xl font-semibold text-gray-900 dark:text-white">
            What schools say about Nuventa Cloud
          </h2>
          {data.average !== null && (
            <p className="mt-4 inline-flex items-center gap-2 text-sm text-gray-600 dark:text-gray-400">
              <Stars rating={data.average} size="w-5 h-5" />
              <span><strong className="text-gray-900 dark:text-white">{data.average.toFixed(1)}</strong> out of 5
                from {data.count} {data.count === 1 ? 'school' : 'schools'}</span>
            </p>
          )}
        </div>

        {/* Flex rather than grid so one or two reviews sit in the middle. */}
        <div className="mt-12 flex flex-wrap justify-center gap-6">
          {data.results.slice(0, shown).map((r) => (
            <div key={r.id} className="w-full sm:w-[calc(50%-12px)] lg:w-[calc(33.333%-16px)]">
              <Card review={r} />
            </div>
          ))}
        </div>

        {data.results.length > shown && (
          <div className="mt-8 text-center">
            <button onClick={() => setShown((n) => n + PAGE)}
              className="px-5 py-2.5 rounded-lg border border-gray-300 dark:border-gray-700 text-sm font-semibold text-gray-800 dark:text-gray-200 hover:border-gray-900 dark:hover:border-white">
              Show more reviews
            </button>
          </div>
        )}
      </div>
    </section>
  );
};

export default Reviews;
