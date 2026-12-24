/**
 * Link previews for school sites (runs on Vercel, before the page is served).
 *
 * WhatsApp, Facebook and the like read a page's tags without running the app,
 * so MetaTagManager comes too late for them and every school's link showed
 * the platform's name and logo. For those apps only, this puts the school's
 * own details into index.html. Everyone else gets the page untouched, and so
 * do they if anything here fails.
 */
const API = 'https://everything-school-management-v2.onrender.com/api/tenants/public';

const PREVIEW_BOTS =
  /whatsapp|facebookexternalhit|facebot|twitterbot|telegrambot|linkedinbot|slackbot|discordbot|skypeuripreview|pinterest|redditbot|viber|snapchat/i;

// Same hosts as detectHostname() in src/contexts/TenantContext.tsx.
const RESERVED = ['www', 'api', 'admin', 'app', 'dashboard', 'mail', 'staging', 'dev'];
const HOSTING = /(^|\.)(vercel\.app|onrender\.com|netlify\.app|herokuapp\.com|railway\.app)$/;

// Public pages worth naming in a preview; labels as in TitleManager.tsx.
const LABELS = {
  '/about': 'About Us',
  '/admissions': 'Admissions',
  '/contact': 'Contact',
  '/login': 'Portal Login',
  '/school_activities': 'Activities',
};

export const config = {
  // Pages only: no built assets, and nothing with a file extension (which
  // also keeps the /index.html request below from coming back through here).
  matcher: '/((?!assets/|.*\\.).*)',
};

/** Where to look the school up, or null when the host is not a school's. */
export function schoolLookupUrl(hostname) {
  const host = hostname.toLowerCase();
  if (HOSTING.test(host) || host === 'nuventacloud.com') return null;
  if (host.endsWith('.nuventacloud.com')) {
    const slug = host.split('.')[0];
    return RESERVED.includes(slug) ? null : `${API}/${encodeURIComponent(slug)}/`;
  }
  const domain = host.replace(/^www\./, '');
  return domain.split('.').length === 2
    ? `${API}/by-domain/?domain=${encodeURIComponent(domain)}`
    : null;
}

const escapeHtml = (text) =>
  String(text).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

/** The logo as a small square JPEG: WhatsApp skips images that are too big. */
function previewImage(logo) {
  const start = (logo || '').indexOf('https://');
  if (start === -1) return '';
  return logo.slice(start).replace('/image/upload/', '/image/upload/c_pad,b_white,w_600,h_600,f_jpg/');
}

export function brandHtml(html, { tenant, settings }, pageUrl) {
  const label = LABELS[pageUrl.pathname.replace(/\/$/, '')];
  const title = label ? `${label} | ${tenant.name}` : tenant.name;
  const description = settings?.school_motto || `The official website and portal of ${tenant.name}.`;
  const image = previewImage(settings?.logo);
  const values = {
    description,
    'og:site_name': tenant.name,
    'og:title': title,
    'og:description': description,
    'og:image': image,
    'og:url': pageUrl.origin + pageUrl.pathname,
    'twitter:card': 'summary', // a square logo, not a wide banner
    'twitter:title': title,
    'twitter:description': description,
    'twitter:image': image,
  };

  let out = html.replace(/<title>[\s\S]*?<\/title>/, () => `<title>${escapeHtml(title)}</title>`);
  for (const [name, value] of Object.entries(values)) {
    // A school without a logo gets no image rather than the platform's.
    out = out.replace(
      new RegExp(`<meta (name|property)="${name}" content="[^"]*"\\s*/?>`),
      (_, attr) => (value ? `<meta ${attr}="${name}" content="${escapeHtml(value)}" />` : ''),
    );
  }
  return out;
}

export default async function middleware(request) {
  if (!PREVIEW_BOTS.test(request.headers.get('user-agent') || '')) return;
  const url = new URL(request.url);
  const lookup = schoolLookupUrl(url.hostname);
  if (!lookup) return;

  try {
    const signal = AbortSignal.timeout(6000);
    const [page, school] = await Promise.all([
      fetch(new URL('/index.html', url), { signal }),
      fetch(lookup, { signal }),
    ]);
    if (!page.ok || !school.ok) return;
    return new Response(brandHtml(await page.text(), await school.json(), url), {
      headers: { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-store' },
    });
  } catch {
    // Too slow or down: the plain page is still better than none.
  }
}
