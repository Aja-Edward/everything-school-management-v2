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

function read(key: string) {
  if (isSharedHost()) return null;
  try {
    return JSON.parse(localStorage.getItem(key) || 'null');
  } catch {
    return null;
  }
}

function write(key: string, value: unknown): void {
  if (isSharedHost()) return;
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch { /* storage blocked: the next visit just starts unbranded */ }
}

export function readSchoolBrand(): SchoolBrand | null {
  const brand = read(KEY);
  return brand?.name ? brand : null;
}

export const rememberSchoolBrand = (brand: SchoolBrand): void => write(KEY, brand);

/** The school's theme (DesignContext's settings), remembered the same way. */
const DESIGN_KEY = 'schoolDesign';

export function readSchoolDesign<T extends { primary_color: string; theme: string }>(): T | null {
  const design = read(DESIGN_KEY);
  return design?.primary_color && design.theme && design.typography ? design : null;
}

export const rememberSchoolDesign = (design: unknown): void => write(DESIGN_KEY, design);
