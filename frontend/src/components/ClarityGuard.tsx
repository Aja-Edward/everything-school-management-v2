import { useEffect } from 'react';
import { useLocation } from 'react-router-dom';

// Pages Clarity must never record: the platform dashboard and the school
// setup link show school and customer data. Keep in step with PRIVATE in the
// Clarity snippet in index.html.
const PRIVATE = ['/platform-admin', '/super-admin', '/setup'];

const isPrivate = (path: string) =>
  PRIVATE.some((p) => path === p || path.startsWith(`${p}/`));

declare global {
  interface Window {
    clarity?: (...args: unknown[]) => void;
  }
}

/**
 * index.html only starts Clarity on public marketing pages. When the app then
 * moves to a private page without a reload (e.g. signing in from
 * /platform-admin/login), Clarity would keep recording, so reload that page:
 * the snippet's guard then leaves Clarity off. Renders nothing.
 */
const ClarityGuard: React.FC = () => {
  const { pathname, search, hash } = useLocation();

  useEffect(() => {
    if (window.clarity && isPrivate(pathname)) {
      window.location.replace(pathname + search + hash);
    }
  }, [pathname, search, hash]);

  return null;
};

export default ClarityGuard;
