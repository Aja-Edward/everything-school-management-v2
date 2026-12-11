// Text colour for a button or badge painted in a school's brand colour.
//
// Schools pick their own primary colour, so white text is not always
// readable on it: God's Treasure's red (#f74746) gives white only 3.5:1,
// below the 4.5:1 WCAG AA needs for normal text. This picks whichever of
// white or near-black contrasts more, using WCAG's own luminance formula.

const DARK_TEXT = '#111827'; // Tailwind gray-900
const LIGHT_TEXT = '#ffffff';

const channel = (value: number): number => {
  const c = value / 255;
  return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
};

const relativeLuminance = (hex: string): number | null => {
  let h = hex.trim().replace(/^#/, '');
  if (h.length === 3) h = h.split('').map((c) => c + c).join('');
  if (!/^[0-9a-f]{6}$/i.test(h)) return null;
  const n = parseInt(h, 16);
  return (
    0.2126 * channel((n >> 16) & 255) +
    0.7152 * channel((n >> 8) & 255) +
    0.0722 * channel(n & 255)
  );
};

const contrast = (a: number, b: number): number =>
  (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);

/** White or near-black, whichever reads better on `background` (a hex colour). */
export const readableTextColor = (background: string): string => {
  const bg = relativeLuminance(background);
  if (bg === null) return LIGHT_TEXT;
  const onLight = contrast(bg, relativeLuminance(LIGHT_TEXT)!);
  const onDark = contrast(bg, relativeLuminance(DARK_TEXT)!);
  return onLight >= onDark ? LIGHT_TEXT : DARK_TEXT;
};

/**
 * The school's colour, darkened just enough to read on white (4.5:1), for
 * links, labels and buttons with white text. Colours that already pass come
 * back unchanged, so most schools see no difference; God's Treasure's
 * #f74746 becomes a deeper red. Anything that isn't a hex colour is returned
 * as it is.
 */
export const accessibleAccent = (color: string, minContrast = 4.5): string => {
  let h = color.trim().replace(/^#/, '');
  if (h.length === 3) h = h.split('').map((c) => c + c).join('');
  if (!/^[0-9a-f]{6}$/i.test(h)) return color;
  const white = relativeLuminance(LIGHT_TEXT)!;
  const n = parseInt(h, 16);
  const rgb = [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  for (let f = 1; f >= 0; f -= 0.02) {
    const hex = rgb.map((c) => Math.round(c * f).toString(16).padStart(2, '0')).join('');
    if (contrast(relativeLuminance(hex)!, white) >= minContrast) return `#${hex}`;
  }
  return DARK_TEXT;
};
