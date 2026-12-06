/**
 * Which server the browser should call for the API.
 *
 * The API's own address (everything-school-management-v2.onrender.com) is a
 * different site from the school's page, so its login cookie is a
 * third-party cookie. iPhones block those, and parents there were logged out
 * ("session expired") straight after signing in.
 *
 * api.nuventacloud.com points at the same backend. For a page on
 * nuventacloud.com (www or any school subdomain) it is the same site, so the
 * cookie is first-party and every browser keeps it.
 *
 * Off unless VITE_PLATFORM_API_ORIGIN is set at build time (for example
 * https://api.nuventacloud.com). Schools on their own domain are left on the
 * configured address; for them api.nuventacloud.com would still be another
 * site.
 */

export const PLATFORM_DOMAIN = 'nuventacloud.com';

export const isPlatformHost = (hostname: string): boolean => {
  const host = hostname.toLowerCase();
  return host === PLATFORM_DOMAIN || host.endsWith(`.${PLATFORM_DOMAIN}`);
};

/**
 * Swap the server part of an absolute API URL for the platform API origin,
 * keeping its path exactly as configured. Relative or unparseable values, and
 * pages not on nuventacloud.com, are returned unchanged.
 */
export const withPlatformApiOrigin = (
  url: string,
  platformOrigin: string | undefined = import.meta.env.VITE_PLATFORM_API_ORIGIN,
  hostname: string | undefined = typeof window !== 'undefined' ? window.location.hostname : undefined,
): string => {
  if (!url || !platformOrigin || !hostname || !isPlatformHost(hostname)) return url;

  let configured: URL;
  let target: URL;
  try {
    configured = new URL(url);
    target = new URL(platformOrigin);
  } catch {
    return url;
  }
  if (!/^https?:$/.test(configured.protocol)) return url;

  return target.origin + url.slice(configured.origin.length);
};
