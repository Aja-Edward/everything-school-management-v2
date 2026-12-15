/**
 * Shared building blocks for dashboard pages.
 *
 * Every accent uses Tailwind's primary-* scale, which DesignContext sets from
 * the school's primary_color, so pages built from these follow each school's
 * colour. Green, amber and red are kept for status, warnings and delete, and
 * mean the same thing at every school.
 */
import React from 'react';
import { AlertCircle, Loader2, RefreshCw, X, ChevronLeft, ChevronRight } from 'lucide-react';

// ─── Class strings ────────────────────────────────────────────────────────────

const inputBase =
  'px-3 py-2.5 rounded-xl border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-900 ' +
  'text-sm font-medium text-gray-800 dark:text-gray-100 placeholder:text-gray-400 ' +
  'focus:outline-none focus:ring-2 focus:ring-primary-500/40 focus:border-primary-500 ' +
  'disabled:bg-gray-50 disabled:text-gray-400 dark:disabled:bg-gray-800 transition';

export const ui = {
  card: 'bg-white dark:bg-gray-800 rounded-2xl border border-gray-100 dark:border-gray-700 shadow-sm',
  label: 'block text-[10px] font-bold tracking-[0.14em] uppercase text-gray-400 dark:text-gray-500 mb-1.5',
  /** Inputs and selects without a width, for toolbars. */
  inputBase,
  input: `w-full ${inputBase}`,
  btnPrimary:
    'inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-primary-600 hover:bg-primary-700 ' +
    'disabled:opacity-50 disabled:cursor-not-allowed text-white text-sm font-bold shadow-sm transition-colors',
  btnSecondary:
    'inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl border border-gray-200 dark:border-gray-600 ' +
    'bg-white dark:bg-gray-800 text-sm font-bold text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:hover:bg-gray-700 ' +
    'disabled:opacity-50 transition-colors',
  btnDanger:
    'inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-red-600 hover:bg-red-700 ' +
    'disabled:opacity-50 text-white text-sm font-bold transition-colors',
  link: 'font-semibold text-primary-600 hover:text-primary-700 dark:text-primary-400',
  iconBtn:
    'p-2 rounded-lg text-gray-400 hover:text-gray-900 hover:bg-gray-100 dark:hover:bg-gray-700 dark:hover:text-gray-100 transition-colors',
  iconBtnDanger:
    'p-2 rounded-lg text-gray-400 hover:text-red-600 hover:bg-red-50 dark:hover:bg-red-500/10 transition-colors',
  th: 'px-5 py-3 text-left text-[10px] font-bold tracking-[0.14em] uppercase text-gray-400 whitespace-nowrap',
  td: 'px-5 py-3.5',
  row: 'hover:bg-gray-50/70 dark:hover:bg-gray-700/30 transition-colors',
};

// ─── Layout ───────────────────────────────────────────────────────────────────

/** Page body. The admin layout already supplies the grey background and padding. */
export const Page: React.FC<{ children: React.ReactNode; className?: string }> = ({ children, className = '' }) => (
  <div className={`max-w-7xl mx-auto space-y-6 ${className}`}>{children}</div>
);

export const PageHeader: React.FC<{
  eyebrow?: string;
  title: string;
  description?: React.ReactNode;
  actions?: React.ReactNode;
}> = ({ eyebrow, title, description, actions }) => (
  <div className="flex items-end justify-between flex-wrap gap-4">
    <div className="min-w-0">
      {eyebrow && (
        <p className="text-[10px] font-bold tracking-[0.16em] uppercase text-primary-600 dark:text-primary-400 mb-1">
          {eyebrow}
        </p>
      )}
      <h1 className="text-2xl sm:text-3xl font-bold text-gray-900 dark:text-gray-100">{title}</h1>
      {description && <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">{description}</p>}
    </div>
    {actions && <div className="flex items-center gap-2 flex-wrap">{actions}</div>}
  </div>
);

export const StatTile: React.FC<{
  label: string;
  value: React.ReactNode;
  note?: string;
  icon?: React.ElementType;
  warn?: boolean;
}> = ({ label, value, note, icon: Icon, warn }) => (
  <div className={`${ui.card} px-4 py-4 flex items-start justify-between gap-3`}>
    <div className="min-w-0">
      <p className="text-[10px] font-bold tracking-[0.16em] uppercase text-gray-400 mb-1.5">{label}</p>
      <p className={`text-2xl font-bold leading-none ${warn ? 'text-amber-600' : 'text-gray-900 dark:text-gray-100'}`}>
        {value}
      </p>
      {note && <p className="text-xs text-gray-400 mt-1.5">{note}</p>}
    </div>
    {Icon && (
      <div
        className={`p-2 rounded-xl flex-shrink-0 ${
          warn
            ? 'bg-amber-50 text-amber-600 dark:bg-amber-500/10'
            : 'bg-primary-50 text-primary-600 dark:bg-primary-500/10 dark:text-primary-400'
        }`}
      >
        <Icon size={18} />
      </div>
    )}
  </div>
);

// ─── Small pieces ─────────────────────────────────────────────────────────────

export const StatusPill: React.FC<{ active: boolean; activeLabel?: string; inactiveLabel?: string }> = ({
  active,
  activeLabel = 'Active',
  inactiveLabel = 'Inactive',
}) => (
  <span
    className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-xs font-semibold whitespace-nowrap ${
      active
        ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-400'
        : 'bg-gray-100 text-gray-500 dark:bg-gray-700 dark:text-gray-400'
    }`}
  >
    <span className={`w-1.5 h-1.5 rounded-full ${active ? 'bg-emerald-500' : 'bg-gray-400'}`} />
    {active ? activeLabel : inactiveLabel}
  </span>
);

/** A neutral tag in the school's colour, e.g. a level or a subject. */
export const Tag: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-semibold bg-primary-50 text-primary-700 dark:bg-primary-500/10 dark:text-primary-300 whitespace-nowrap">
    {children}
  </span>
);

export const Avatar: React.FC<{ name: string; photo?: string | null; size?: 'sm' | 'md' | 'lg' }> = ({
  name,
  photo,
  size = 'sm',
}) => {
  const [failed, setFailed] = React.useState(false);
  const dims = size === 'lg' ? 'w-16 h-16 text-lg' : size === 'md' ? 'w-11 h-11 text-sm' : 'w-9 h-9 text-xs';
  const initials = name
    .split(' ')
    .filter(Boolean)
    .slice(0, 2)
    .map(w => w[0])
    .join('')
    .toUpperCase();
  const src = photo && !failed ? (photo.startsWith('http') ? photo : `${import.meta.env.VITE_API_URL || ''}${photo}`) : null;
  return (
    <div
      className={`${dims} rounded-full flex items-center justify-center overflow-hidden flex-shrink-0 bg-primary-100 text-primary-700 dark:bg-primary-500/20 dark:text-primary-300 font-bold`}
    >
      {src ? <img src={src} alt={name} className="w-full h-full object-cover" onError={() => setFailed(true)} /> : initials}
    </div>
  );
};

export const SegmentedControl = <T extends string>({
  value,
  onChange,
  options,
  label,
}: {
  value: T;
  onChange: (v: T) => void;
  options: { value: T; label?: string; icon?: React.ElementType; title?: string }[];
  label?: string;
}) => (
  <div className="flex rounded-xl bg-gray-100 dark:bg-gray-700 p-1" role="group" aria-label={label}>
    {options.map(o => (
      <button
        key={o.value}
        type="button"
        onClick={() => onChange(o.value)}
        aria-pressed={value === o.value}
        title={o.title ?? o.label}
        className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-semibold transition-colors ${
          value === o.value
            ? 'bg-white dark:bg-gray-900 text-primary-700 dark:text-primary-300 shadow-sm'
            : 'text-gray-500 hover:text-gray-800 dark:text-gray-400 dark:hover:text-gray-200'
        }`}
      >
        {o.icon && <o.icon size={15} />}
        {o.label}
      </button>
    ))}
  </div>
);

// ─── States ───────────────────────────────────────────────────────────────────

export const LoadingState: React.FC<{ label?: string }> = ({ label = 'Loading…' }) => (
  <div className="min-h-[50vh] flex items-center justify-center">
    <div className="text-center text-gray-400">
      <Loader2 size={28} className="animate-spin mx-auto mb-3 text-primary-500" />
      <p className="text-sm">{label}</p>
    </div>
  </div>
);

export const ErrorState: React.FC<{ title: string; message?: string | null; onRetry?: () => void }> = ({
  title,
  message,
  onRetry,
}) => (
  <div className="min-h-[50vh] flex items-center justify-center p-6">
    <div className={`${ui.card} p-8 text-center max-w-md`}>
      <AlertCircle size={28} className="text-red-400 mx-auto mb-3" />
      <p className="text-sm font-bold text-gray-800 dark:text-gray-100 mb-1">{title}</p>
      {message && <p className="text-sm text-gray-400 mb-5">{message}</p>}
      {onRetry && (
        <button onClick={onRetry} className={ui.btnPrimary}>
          <RefreshCw size={14} /> Try again
        </button>
      )}
    </div>
  </div>
);

export const EmptyState: React.FC<{
  icon: React.ElementType;
  title: string;
  message?: string;
  action?: React.ReactNode;
}> = ({ icon: Icon, title, message, action }) => (
  <div className={`${ui.card} py-16 px-6 text-center`}>
    <div className="w-12 h-12 rounded-2xl bg-primary-50 dark:bg-primary-500/10 flex items-center justify-center mx-auto mb-4">
      <Icon size={22} className="text-primary-500" />
    </div>
    <p className="font-bold text-gray-800 dark:text-gray-100">{title}</p>
    {message && <p className="text-sm text-gray-400 mt-1">{message}</p>}
    {action && <div className="mt-5">{action}</div>}
  </div>
);

// ─── Pagination ───────────────────────────────────────────────────────────────

export const Pagination: React.FC<{
  page: number;
  pageSize: number;
  total: number;
  onPage: (p: number) => void;
  noun?: string;
}> = ({ page, pageSize, total, onPage, noun = 'items' }) => {
  const pages = Math.ceil(total / pageSize);
  if (pages <= 1) return null;
  const shown = Array.from({ length: pages }, (_, i) => i + 1)
    .filter(p => p === 1 || p === pages || Math.abs(p - page) <= 1)
    .reduce<(number | '…')[]>((acc, p, i, arr) => {
      if (i > 0 && p - (arr[i - 1] as number) > 1) acc.push('…');
      acc.push(p);
      return acc;
    }, []);
  return (
    <div className={`${ui.card} flex items-center justify-between flex-wrap gap-3 px-4 py-3`}>
      <p className="text-sm text-gray-500 dark:text-gray-400">
        Showing {(page - 1) * pageSize + 1}–{Math.min(page * pageSize, total)} of {total} {noun}
      </p>
      <div className="flex items-center gap-1">
        <button onClick={() => onPage(page - 1)} disabled={page === 1} className={`${ui.iconBtn} disabled:opacity-30`} aria-label="Previous page">
          <ChevronLeft size={16} />
        </button>
        {shown.map((p, i) =>
          p === '…' ? (
            <span key={`gap-${i}`} className="px-2 text-sm text-gray-400">…</span>
          ) : (
            <button
              key={p}
              onClick={() => onPage(p)}
              aria-current={p === page ? 'page' : undefined}
              className={`min-w-[2.25rem] px-2.5 py-1.5 rounded-lg text-sm font-semibold transition-colors ${
                p === page
                  ? 'bg-primary-600 text-white'
                  : 'text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700'
              }`}
            >
              {p}
            </button>
          )
        )}
        <button onClick={() => onPage(page + 1)} disabled={page === pages} className={`${ui.iconBtn} disabled:opacity-30`} aria-label="Next page">
          <ChevronRight size={16} />
        </button>
      </div>
    </div>
  );
};

// ─── Modal ────────────────────────────────────────────────────────────────────

export const Modal: React.FC<{
  title: React.ReactNode;
  subtitle?: React.ReactNode;
  onClose: () => void;
  width?: string;
  footer?: React.ReactNode;
  children: React.ReactNode;
}> = ({ title, subtitle, onClose, width = 'max-w-2xl', footer, children }) => {
  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  return (
    <div className="fixed inset-0 bg-gray-900/50 backdrop-blur-sm flex items-center justify-center z-50 p-4" onClick={onClose}>
      <div
        className={`${ui.card} ${width} w-full max-h-[90vh] flex flex-col shadow-xl`}
        onClick={e => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
      >
        <div className="flex items-start justify-between gap-4 px-6 pt-5 pb-4 border-b border-gray-100 dark:border-gray-700">
          <div className="min-w-0">
            <h2 className="text-lg font-bold text-gray-900 dark:text-gray-100">{title}</h2>
            {subtitle && <p className="text-sm text-gray-500 dark:text-gray-400 mt-0.5">{subtitle}</p>}
          </div>
          <button type="button" onClick={onClose} className={ui.iconBtn} aria-label="Close">
            <X size={18} />
          </button>
        </div>
        <div className="overflow-y-auto px-6 py-5">{children}</div>
        {footer && (
          <div className="flex justify-end gap-3 flex-wrap px-6 py-4 border-t border-gray-100 dark:border-gray-700">{footer}</div>
        )}
      </div>
    </div>
  );
};
