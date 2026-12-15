/**
 * Which server the browser should call for the API.
 *
 * The API's own address (everything-school-management-v2.onrender.com) is a
 * different site from the school's page, so its login cookie is a
 * third-party cookie. iPhones and Safari block those, as do Android browsers
 * with third-party cookies turned off, and parents there were logged out
 * ("session expired") straight after signing in.
 *
 * - Pages on nuventacloud.com (www or any school subdomain) call
 *   api.nuventacloud.com, which points at the same backend. It is the same
 *   site, so the cookie is first-party. Off unless VITE_PLATFORM_API_ORIGIN
 *   is set at build time (for example https://api.nuventacloud.com).
 *
 * - Pages on a school's own domain (www.godstreasureschools.com) call the
 *   page's own address, /api/..., which vercel.json passes through to the
 *   backend. The cookie is then set by the school's own domain. Off unless
 *   VITE_SAME_ORIGIN_API is "true" at build time.
 *
 * Subdomains are kept off the pass-through so their traffic does not count
 * against Vercel's transfer allowance.
 */

export const PLATFORM_DOMAIN = 'nuventacloud.com';

export const isPlatformHost = (hostname: string): boolean => {
  const host = hostname.toLowerCase();
  return host === PLATFORM_DOMAIN || host.endsWith(`.${PLATFORM_DOMAIN}`);
};

const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1', '[::1]', '::1']);

const isLocalHost = (hostname: string): boolean => {
  const host = hostname.toLowerCase();
  return LOCAL_HOSTS.has(host) || host.endsWith('.localhost');
};

const currentOrigin = (): string | undefined =>
  typeof window !== 'undefined' ? window.location.origin : undefined;

/**
 * Swap the server part of an absolute API URL, keeping its path exactly as
 * configured: for the platform API origin on nuventacloud.com pages, or for
 * the page's own origin on a school's own domain. Relative or unparseable
 * values, local development and anything switched off are returned unchanged.
 */
export const withPlatformApiOrigin = (
  url: string,
  platformOrigin: string | undefined = import.meta.env.VITE_PLATFORM_API_ORIGIN,
  pageOrigin: string | undefined = currentOrigin(),
  sameOriginApi: string | boolean | undefined = import.meta.env.VITE_SAME_ORIGIN_API,
): string => {
  if (!url || !pageOrigin) return url;

  let configured: URL;
  let page: URL;
  try {
    configured = new URL(url);
    page = new URL(pageOrigin);
  } catch {
    return url;
  }
  if (!/^https?:$/.test(configured.protocol)) return url;

  const path = url.slice(configured.origin.length);
  const hostname = page.hostname;

  if (isPlatformHost(hostname)) {
    if (!platformOrigin) return url;
    try {
      return new URL(platformOrigin).origin + path;
    } catch {
      return url;
    }
  }

  const sameOriginOn = sameOriginApi === true || sameOriginApi === 'true';
  if (sameOriginOn && page.protocol === 'https:' && !isLocalHost(hostname)) {
    return page.origin + path;
  }

  return url;
};
