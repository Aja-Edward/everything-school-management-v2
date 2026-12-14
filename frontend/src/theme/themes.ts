/**
 * School themes.
 *
 * The app is styled with Tailwind's grey, blue, indigo, purple, violet and
 * black classes. tailwind.config.js routes those colours, and the corner
 * radius, through CSS variables (--th-*) whose fallbacks are Tailwind's own
 * values, so with no variables set the app looks exactly as it always has:
 * that is the Classic theme.
 *
 * Every other theme sets those variables:
 *   accent    blue + indigo   -> the school's primary colour
 *             purple + violet -> the school's secondary colour
 *   neutrals  gray + slate    -> the theme's grey family (cool, neutral, warm, or tinted
 *                                with the school's colour)
 *   ink       black           -> the theme's dark colour (buttons, headers, active items)
 *   radius    rounded-*       -> sharp, standard, soft or round corners
 *   shadows   shadow-*        -> flat, crisp, soft or lifted (CSS injected while active)
 *
 * Theme ids that schools saved before these themes existed (modern, vibrant,
 * premium, dark, ...) all look like Classic, so nobody's portal changes until
 * the school picks a new theme.
 */

export type ThemeId =
  | 'default' | 'brand' | 'bold' | 'studio' | 'clean' | 'warm' | 'executive' | 'playful';

type Neutral = 'gray' | 'slate' | 'zinc' | 'stone' | 'tinted';
type Ink = 'black' | 'charcoal' | 'brand' | 'navy' | 'primary';
type Radius = 'sharp' | 'standard' | 'soft' | 'round';
type Shadow = 'standard' | 'flat' | 'crisp' | 'soft' | 'lifted';

export interface ThemeDef {
  id: ThemeId;
  name: string;
  tagline: string;
  bestFor: string;
  neutral: Neutral;
  ink: Ink;
  radius: Radius;
  shadow: Shadow;
  /** False only for Classic: blues stay Tailwind blue. */
  accent: boolean;
}

export const THEMES: ThemeDef[] = [
  {
    id: 'default', name: 'Classic', tagline: 'The portal as it has always looked',
    bestFor: 'Any school', neutral: 'gray', ink: 'black', radius: 'standard', shadow: 'standard',
    accent: false,
  },
  {
    id: 'brand', name: 'Signature', tagline: 'Your school colours on every screen',
    bestFor: 'Schools with a strong identity', neutral: 'slate', ink: 'brand', radius: 'standard',
    shadow: 'soft', accent: true,
  },
  {
    id: 'bold', name: 'Bold', tagline: 'Headers and buttons in your full colour',
    bestFor: 'Confident, lively branding', neutral: 'gray', ink: 'primary', radius: 'soft',
    shadow: 'crisp', accent: true,
  },
  {
    id: 'studio', name: 'Studio', tagline: 'Modern, roomy and softly lifted',
    bestFor: 'Modern and international schools', neutral: 'zinc', ink: 'charcoal', radius: 'soft',
    shadow: 'lifted', accent: true,
  },
  {
    id: 'clean', name: 'Clean', tagline: 'Flat, crisp lines with no clutter',
    bestFor: 'A calm, minimal look', neutral: 'zinc', ink: 'charcoal', radius: 'sharp',
    shadow: 'flat', accent: true,
  },
  {
    id: 'warm', name: 'Heritage', tagline: 'Warm stone tones and gentle curves',
    bestFor: 'Traditional and faith schools', neutral: 'stone', ink: 'brand', radius: 'soft',
    shadow: 'soft', accent: true,
  },
  {
    id: 'executive', name: 'Executive', tagline: 'Sharp, structured and formal',
    bestFor: 'Secondary schools and colleges', neutral: 'slate', ink: 'navy', radius: 'sharp',
    shadow: 'crisp', accent: true,
  },
  {
    id: 'playful', name: 'Playful', tagline: 'Rounded and tinted with your colour',
    bestFor: 'Nursery and primary schools', neutral: 'tinted', ink: 'brand', radius: 'round',
    shadow: 'lifted', accent: true,
  },
];

export const themeById = (id: string | undefined | null): ThemeDef =>
  THEMES.find((t) => t.id === id) || THEMES[0];

// ── Colour helpers ──────────────────────────────────────────────────────────

type RGB = [number, number, number];
const SHADES = [50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950] as const;

export const hexToRgb = (hex: string): RGB | null => {
  const m = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex || '');
  return m ? [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)] : null;
};
const mix = (a: RGB, b: RGB, t: number): RGB =>
  [0, 1, 2].map((i) => Math.round(a[i] + (b[i] - a[i]) * t)) as RGB;
const ch = (c: RGB) => `${c[0]} ${c[1]} ${c[2]}`;
const WHITE: RGB = [255, 255, 255];
const BLACK: RGB = [0, 0, 0];

// Same stops DesignContext uses for the `primary` palette.
const STOPS: Record<number, number> = {
  50: -0.95, 100: -0.9, 200: -0.75, 300: -0.6, 400: -0.3,
  500: 0, 600: 0.12, 700: 0.26, 800: 0.4, 900: 0.53, 950: 0.7,
};
/** Contrast of white writing on a colour (WCAG). */
export const contrastWithWhite = (c: RGB) => {
  const lin = (v: number) => {
    const x = v / 255;
    return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4;
  };
  const lum = 0.2126 * lin(c[0]) + 0.7152 * lin(c[1]) + 0.0722 * lin(c[2]);
  return 1.05 / (lum + 0.05);
};

/** Buttons carry white writing on shade 600, so a very light colour is darkened until it reads. */
const readable = (c: RGB): RGB => {
  let out = c;
  for (let i = 0; i < 40 && contrastWithWhite(mix(out, BLACK, STOPS[600])) < 3; i++) {
    out = mix(out, BLACK, 0.08);
  }
  return out;
};

export const scaleFrom = (hex: string): Record<number, RGB> | null => {
  const parsed = hexToRgb(hex);
  if (!parsed) return null;
  const base = readable(parsed);
  const out: Record<number, RGB> = {};
  SHADES.forEach((s) => {
    const m = STOPS[s];
    out[s] = m < 0 ? mix(base, WHITE, -m) : mix(base, BLACK, m);
  });
  return out;
};

// Tailwind's grey families (v3.4).
const hexes = (list: string[]): Record<number, RGB> =>
  Object.fromEntries(SHADES.map((s, i) => [s, hexToRgb(list[i]) as RGB]));
const GREYS: Record<Exclude<Neutral, 'tinted'>, Record<number, RGB>> = {
  gray: hexes(['#f9fafb', '#f3f4f6', '#e5e7eb', '#d1d5db', '#9ca3af', '#6b7280', '#4b5563', '#374151', '#1f2937', '#111827', '#030712']),
  slate: hexes(['#f8fafc', '#f1f5f9', '#e2e8f0', '#cbd5e1', '#94a3b8', '#64748b', '#475569', '#334155', '#1e293b', '#0f172a', '#020617']),
  zinc: hexes(['#fafafa', '#f4f4f5', '#e4e4e7', '#d4d4d8', '#a1a1aa', '#71717a', '#52525b', '#3f3f46', '#27272a', '#18181b', '#09090b']),
  stone: hexes(['#fafaf9', '#f5f5f4', '#e7e5e4', '#d6d3d1', '#a8a29e', '#78716c', '#57534e', '#44403c', '#292524', '#1c1917', '#0c0a09']),
};

const neutralScale = (n: Neutral, primary: Record<number, RGB>): Record<number, RGB> => {
  if (n !== 'tinted') return GREYS[n];
  // Slate blended with the same shade of the school's colour, so pale greys
  // stay pale and dark greys stay dark while carrying a little of the hue.
  const amount: Record<number, number> = {
    50: 0.45, 100: 0.4, 200: 0.3, 300: 0.25, 400: 0.18, 500: 0.15,
    600: 0.15, 700: 0.15, 800: 0.15, 900: 0.15, 950: 0.15,
  };
  return Object.fromEntries(
    SHADES.map((s) => [s, mix(GREYS.slate[s], primary[s], amount[s])]),
  ) as Record<number, RGB>;
};

// ── Radius ──────────────────────────────────────────────────────────────────

const RADIUS_KEYS = ['sm', 'DEFAULT', 'md', 'lg', 'xl', '2xl', '3xl'] as const;
const RADII: Record<Radius, string[]> = {
  standard: ['0.25rem', '0.375rem', '0.5rem', '0.625rem', '0.75rem', '1rem', '1.5rem'],
  sharp: ['0.125rem', '0.125rem', '0.1875rem', '0.25rem', '0.3125rem', '0.375rem', '0.5rem'],
  soft: ['0.375rem', '0.5rem', '0.75rem', '0.875rem', '1rem', '1.25rem', '1.75rem'],
  round: ['0.5rem', '0.75rem', '1rem', '1.125rem', '1.375rem', '1.75rem', '2.25rem'],
};

// ── Shadows ─────────────────────────────────────────────────────────────────

const SHADOW_KEYS = ['xs', 'sm', 'DEFAULT', 'md', 'lg', 'xl', '2xl', 'soft', 'card', 'card-hover'] as const;
const shadowSet = (style: Shadow, ink: string, brand: string): Record<string, string> | null => {
  const c = (rgb: string, a: number) => `rgb(${rgb} / ${a})`;
  switch (style) {
    case 'flat':
      return {
        xs: 'none', sm: `0 0 0 1px ${c(ink, 0.06)}`, DEFAULT: `0 0 0 1px ${c(ink, 0.08)}`,
        md: `0 0 0 1px ${c(ink, 0.08)}`, lg: `0 0 0 1px ${c(ink, 0.08)}, 0 2px 4px -2px ${c(ink, 0.06)}`,
        xl: `0 0 0 1px ${c(ink, 0.1)}, 0 4px 8px -4px ${c(ink, 0.08)}`,
        '2xl': `0 0 0 1px ${c(ink, 0.1)}, 0 12px 24px -12px ${c(ink, 0.18)}`,
        soft: `0 0 0 1px ${c(ink, 0.06)}`, card: `0 0 0 1px ${c(ink, 0.07)}`,
        'card-hover': `0 0 0 1px ${c(ink, 0.14)}`,
      };
    case 'crisp':
      return {
        xs: `0 1px 1px 0 ${c(ink, 0.08)}`, sm: `0 1px 2px 0 ${c(ink, 0.12)}`,
        DEFAULT: `0 2px 4px -1px ${c(ink, 0.14)}`, md: `0 3px 6px -2px ${c(ink, 0.15)}`,
        lg: `0 6px 12px -4px ${c(ink, 0.16)}`, xl: `0 12px 20px -8px ${c(ink, 0.18)}`,
        '2xl': `0 20px 40px -16px ${c(ink, 0.3)}`, soft: `0 2px 6px -2px ${c(ink, 0.12)}`,
        card: `0 0 0 1px ${c(ink, 0.08)}, 0 1px 2px 0 ${c(ink, 0.08)}`,
        'card-hover': `0 0 0 1px ${c(ink, 0.1)}, 0 4px 8px -3px ${c(ink, 0.16)}`,
      };
    case 'soft':
      return {
        xs: `0 1px 2px 0 ${c(ink, 0.04)}`, sm: `0 1px 4px 0 ${c(ink, 0.06)}`,
        DEFAULT: `0 4px 12px -2px ${c(ink, 0.08)}`, md: `0 6px 14px -4px ${c(ink, 0.09)}`,
        lg: `0 10px 24px -6px ${c(ink, 0.1)}`, xl: `0 18px 36px -10px ${c(ink, 0.12)}`,
        '2xl': `0 28px 56px -16px ${c(ink, 0.2)}`, soft: `0 4px 20px -6px ${c(ink, 0.08)}`,
        card: `0 0 0 1px ${c(ink, 0.04)}, 0 2px 8px -2px ${c(ink, 0.06)}`,
        'card-hover': `0 0 0 1px ${c(ink, 0.05)}, 0 8px 20px -6px ${c(ink, 0.12)}`,
      };
    case 'lifted':
      return {
        xs: `0 1px 3px 0 ${c(brand, 0.1)}`, sm: `0 2px 8px -2px ${c(brand, 0.14)}`,
        DEFAULT: `0 6px 16px -6px ${c(brand, 0.18)}`, md: `0 8px 20px -8px ${c(brand, 0.2)}`,
        lg: `0 14px 28px -10px ${c(brand, 0.22)}`, xl: `0 22px 40px -14px ${c(brand, 0.26)}`,
        '2xl': `0 32px 64px -20px ${c(brand, 0.32)}`, soft: `0 8px 24px -8px ${c(brand, 0.16)}`,
        card: `0 1px 0 0 ${c(brand, 0.04)}, 0 6px 18px -8px ${c(brand, 0.16)}`,
        'card-hover': `0 12px 28px -10px ${c(brand, 0.24)}`,
      };
    default:
      return null; // standard: the stylesheet's own shadows
  }
};

const cls = (key: string) => (key === 'DEFAULT' ? 'shadow' : `shadow-${key}`);
const esc = (s: string) => s.replace(/:/g, '\\:');

// ── What a theme sets ───────────────────────────────────────────────────────

export interface ThemeOutput {
  /** CSS variables for :root ("--th-gray-100": "243 244 246"). */
  vars: Record<string, string>;
  /** Extra CSS (shadow overrides), empty for Classic. */
  css: string;
}

export const themeOutput = (
  themeId: string | undefined | null,
  primaryHex: string,
  secondaryHex: string,
): ThemeOutput => {
  const theme = themeById(themeId);
  if (!theme.accent) return { vars: {}, css: '' }; // Classic: untouched

  const primary = scaleFrom(primaryHex) || scaleFrom('#4f46e5')!;
  const secondary = scaleFrom(secondaryHex) || primary;
  const vars: Record<string, string> = {};

  SHADES.forEach((s) => {
    vars[`--th-blue-${s}`] = ch(primary[s]);
    vars[`--th-indigo-${s}`] = ch(primary[s]);
    vars[`--th-purple-${s}`] = ch(secondary[s]);
    vars[`--th-violet-${s}`] = ch(secondary[s]);
  });

  const neutral = neutralScale(theme.neutral, primary);
  SHADES.forEach((s) => {
    vars[`--th-gray-${s}`] = ch(neutral[s]);
    vars[`--th-slate-${s}`] = ch(neutral[s]);
  });

  const ink: RGB = {
    black: BLACK,
    charcoal: GREYS.zinc[900],
    brand: primary[950],
    navy: mix(primary[700], GREYS.slate[950], 0.7),
    // The school's colour itself, one shade darker if white writing needs it.
    primary: [700, 800, 900].map((k) => primary[k]).find((c) => contrastWithWhite(c) >= 4.5) || primary[900],
  }[theme.ink];
  vars['--th-black'] = ch(ink);
  // Branded ink also takes the darkest greys (sidebar active item, logo box,
  // headings), which is where most of the app's "near-black" comes from.
  if (theme.ink === 'brand' || theme.ink === 'navy' || theme.ink === 'primary') {
    const deep = theme.ink === 'primary' ? primary[800] : ink;
    vars['--th-gray-900'] = ch(deep);
    vars['--th-slate-900'] = ch(deep);
    vars['--th-gray-950'] = ch(mix(deep, BLACK, 0.3));
    vars['--th-slate-950'] = ch(mix(deep, BLACK, 0.3));
  }

  RADIUS_KEYS.forEach((k, i) => {
    vars[`--th-radius-${k}`] = RADII[theme.radius][i];
  });

  const shadows = shadowSet(theme.shadow, ch(ink), ch(primary[700]));
  let css = '';
  if (shadows) {
    css = SHADOW_KEYS.map((k) => {
      const name = cls(k);
      const sel = [`.${name}`, `.${esc(`hover:${name}`)}:hover`, `.${esc(`group-hover:${name}`)}`]
        .map((s) => `:root[data-app-theme] ${s.startsWith('.group') ? `.group:hover ${s}` : s}`)
        .join(', ');
      return `${sel} { --tw-shadow: ${shadows[k]}; --tw-shadow-colored: ${shadows[k]}; }`;
    }).join('\n');
  }
  return { vars, css };
};

/** Every variable any theme may set, so switching themes clears the last one. */
export const ALL_THEME_VARS: string[] = [
  ...SHADES.flatMap((s) => ['blue', 'indigo', 'purple', 'violet', 'gray', 'slate'].map((f) => `--th-${f}-${s}`)),
  '--th-black',
  ...RADIUS_KEYS.map((k) => `--th-radius-${k}`),
];

/** Colours a picker card shows for a theme, from the school's own colours. */
export const themeSwatch = (themeId: string, primaryHex: string, secondaryHex: string) => {
  const t = themeById(themeId);
  const out = themeOutput(themeId, primaryHex, secondaryHex);
  const rgb = (k: string, fallback: string) => (out.vars[k] ? `rgb(${out.vars[k]})` : fallback);
  return {
    page: rgb('--th-gray-50', '#f9fafb'),
    border: rgb('--th-gray-200', '#e5e7eb'),
    muted: rgb('--th-gray-400', '#9ca3af'),
    text: rgb('--th-gray-800', '#1f2937'),
    accent: rgb('--th-blue-600', '#2563eb'),
    accentSoft: rgb('--th-blue-100', '#dbeafe'),
    second: rgb('--th-purple-500', '#a855f7'),
    ink: rgb('--th-black', '#000000'),
    radius: (out.vars['--th-radius-lg'] || RADII[t.radius][3]),
    shadow: t.shadow,
  };
};
