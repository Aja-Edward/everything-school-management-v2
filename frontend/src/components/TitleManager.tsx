import { useEffect } from 'react';
import { useLocation } from 'react-router-dom';
import { isSchoolSite, useTenant } from '@/contexts/TenantContext';
import { readSchoolBrand } from '@/utils/schoolBrand';

const PLATFORM_NAME = 'Nuventa Cloud';
// The marketing homepage's title, for search results. Never on a school's own
// homepage, which is just the school's name.
const PLATFORM_HOME_LABEL = 'School Management Software for Nigerian Schools';

const PATH_LABELS: Record<string, string> = {
  '/':            '',
  '/about':       'About Us',
  '/admissions':  'Admissions',
  '/contact':     'Contact',
  '/login':       'Portal Login',
  '/school_activities': 'Activities',
  '/how-to-apply': 'How It Works',
  '/book-demo':   'Book a Free Demo',
  '/review':      'Leave a Review',
  '/school-login': 'School Login',
  '/verify-email': 'Verify Email',
  '/onboarding/register': 'Register Your School',
  '/onboarding/services':  'Select Services',
  '/onboarding/complete':  'Registration Complete',
  '/setup':       'Setup',
  '/student/dashboard':  'Student Dashboard',
  '/parent/dashboard':   'Parent Dashboard',
  '/teacher/dashboard':  'Teacher Dashboard',
  '/admin/dashboard':    'Admin Dashboard',
  '/admin/settings':     'Settings',
  '/admin/fee-payments': 'Fee Payments',
};

function getLabelForPath(pathname: string): string {
  // Exact match first
  if (pathname in PATH_LABELS) return PATH_LABELS[pathname];

  // Prefix match for nested routes
  const segments = pathname.split('/').filter(Boolean);
  if (segments.length >= 2) {
    const topTwo = `/${segments[0]}/${segments[1]}`;
    if (topTwo in PATH_LABELS) return PATH_LABELS[topTwo];
  }
  if (segments.length >= 1) {
    const top = `/${segments[0]}`;
    if (top in PATH_LABELS) return PATH_LABELS[top];
  }

  // Capitalise last path segment as fallback
  const last = segments[segments.length - 1];
  return last ? last.replace(/-/g, ' ').replace(/\b\w/g, c => c.toUpperCase()) : '';
}

const TitleManager: React.FC = () => {
  const { pathname } = useLocation();
  const { tenant, isSubdomain } = useTenant();

  useEffect(() => {
    // A school's site never shows the platform's name, not even while the
    // school is loading: use the remembered name, or the page's label alone.
    const onSchoolSite = isSubdomain || isSchoolSite();
    const base = onSchoolSite ? (tenant?.name ?? readSchoolBrand()?.name) : PLATFORM_NAME;
    const label = pathname === '/' && !onSchoolSite ? PLATFORM_HOME_LABEL : getLabelForPath(pathname);
    document.title = [label, base].filter(Boolean).join(' | ') || 'Loading…';
  }, [pathname, tenant, isSubdomain]);

  return null;
};

export default TitleManager;
