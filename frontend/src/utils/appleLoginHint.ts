/**
 * When to point a visitor on a school's own domain at its nuventacloud.com
 * address instead.
 *
 * On a school's own domain (www.godstreasureschools.com) the API is on
 * another site, so the login cookie is a third-party cookie. Apple's browsers
 * block those (every browser on iPhone and iPad, and Safari on a Mac), so the
 * visitor is logged out straight after signing in. The school's
 * nuventacloud.com address calls api.nuventacloud.com, the same site, so it
 * works there. See services/apiOrigin.ts.
 */

import { isPlatformHost, PLATFORM_DOMAIN } from '@/services/apiOrigin';

export interface BrowserInfo {
  userAgent: string;
  platform?: string;
  maxTouchPoints?: number;
}

/** Every iPhone/iPad browser, and Safari on a Mac. */
export const blocksThirdPartyCookies = ({ userAgent, platform, maxTouchPoints }: BrowserInfo): boolean => {
  const ua = userAgent || '';
  // iPadOS reports itself as a Mac; touch support gives it away.
  const isIOS = /iPhone|iPad|iPod/i.test(ua) || (platform === 'MacIntel' && (maxTouchPoints ?? 0) > 1);
  if (isIOS) return true;
  const isMacSafari = /Macintosh/i.test(ua)
    && /Safari\//.test(ua)
    && !/Chrome|Chromium|CriOS|FxiOS|Firefox|Edg|OPR/i.test(ua);
  return isMacSafari;
};

const isLocalHost = (hostname: string): boolean => {
  const host = hostname.toLowerCase();
  return host === 'localhost' || host === '127.0.0.1' || host.endsWith('.localhost');
};

/**
 * The school's nuventacloud.com login page if this visitor should be sent
 * there, otherwise null.
 */
export const platformLoginHint = (
  slug: string | undefined | null,
  hostname: string,
  browser: BrowserInfo,
): string | null => {
  if (!slug || !hostname) return null;
  if (isPlatformHost(hostname) || isLocalHost(hostname)) return null;
  if (!blocksThirdPartyCookies(browser)) return null;
  return `https://${slug}.${PLATFORM_DOMAIN}/login`;
};
