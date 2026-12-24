/**
 * The school's branding, remembered in the browser so the next visit can show
 * it before the app has asked the server which school this is.
 *
 * Written by <FaviconUpdater /> and also read by the inline script in
 * index.html: keep the key and field names in step with it. Storage is per
 * origin and each school has its own, so there is one entry and no expiry;
 * every visit refreshes it.
 */
export interface SchoolBrand {
  name: string;
  logo: string;
  favicon: string;
  color: string;
}

const KEY = 'schoolBrand';

// Plain localhost can be any school (?tenant=), so nothing is kept there.
const isSharedHost = () => ['localhost', '127.0.0.1'].includes(window.location.hostname);

export function readSchoolBrand(): SchoolBrand | null {
  if (isSharedHost()) return null;
  try {
    const brand = JSON.parse(localStorage.getItem(KEY) || 'null');
    return brand && brand.name ? brand : null;
  } catch {
    return null;
  }
}

export function rememberSchoolBrand(brand: SchoolBrand): void {
  if (isSharedHost()) return;
  try {
    localStorage.setItem(KEY, JSON.stringify(brand));
  } catch { /* storage blocked: the next visit just starts unbranded */ }
}
