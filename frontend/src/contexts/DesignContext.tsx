import React, { createContext, useContext, useEffect, useLayoutEffect, useMemo, useState, useCallback } from 'react';
import api, { getTenantSlug } from '@/services/api';
import { isSchoolSite, useTenant } from '@/contexts/TenantContext';
import { readSchoolDesign, rememberSchoolDesign } from '@/utils/schoolBrand';
import { ALL_THEME_VARS, themeById, themeOutput } from '@/theme/themes';

// ============================================================================
// UTILS
// ============================================================================

const hexToRgb = (hex: string) => {
  const result = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex);
  return result
    ? {
        r: parseInt(result[1], 16),
        g: parseInt(result[2], 16),
        b: parseInt(result[3], 16),
      }
    : null;
};

/**
 * Build a Tailwind-style 50..950 scale from the school's single brand colour.
 *
 * The Design Settings screen lets a school pick primary_color, but
 * tailwind.config.js defined `primary` as a fixed indigo palette, so nothing
 * ever consumed the choice. These variables are what that palette now reads.
 *
 * Values are emitted as space-separated RGB channels ("79 70 229") rather than
 * hex, so Tailwind can compose them with opacity modifiers such as
 * bg-primary-600/50 via rgb(var(--x) / <alpha-value>).
 */
const PRIMARY_STOPS: Array<[number, number]> = [
  // [shade, mix] — negative mixes toward white, positive toward black
  [50, -0.95], [100, -0.9], [200, -0.75], [300, -0.6], [400, -0.3],
  [500, 0], [600, 0.12], [700, 0.26], [800, 0.4], [900, 0.53], [950, 0.7],
];

const primaryScale = (hex: string): Array<[number, string]> => {
  const rgb = hexToRgb(hex);
  if (!rgb) return [];
  return PRIMARY_STOPS.map(([shade, mix]) => {
    const target = mix < 0 ? 255 : 0;
    const amount = Math.abs(mix);
    const ch = (v: number) => Math.round(v + (target - v) * amount);
    return [shade, `${ch(rgb.r)} ${ch(rgb.g)} ${ch(rgb.b)}`] as [number, string];
  });
};

const DEFAULT_SETTINGS: DesignSettings = {
  primary_color: '#3B82F6',
  secondary_color: '#10B981',
  theme: 'default',
  animations_enabled: true,
  compact_mode: false,
  typography: 'Inter',
  border_radius: 'rounded-lg',
  shadow_style: 'shadow-md',
};

// ============================================================================
// TYPES
// ============================================================================

interface DesignSettings {
  primary_color: string;
  secondary_color?: string;
  theme: string;
  animations_enabled: boolean;
  compact_mode: boolean;
  typography: string;
  border_radius: string;
  shadow_style: string;
}

interface DesignContextType {
  settings: DesignSettings | null;
  updateSettings: (settings: DesignSettings) => void;
  applyDesignSettings: (settings: DesignSettings) => void;
}

// ============================================================================
// CONTEXT
// ============================================================================

const DesignContext = createContext<DesignContextType | undefined>(undefined);

export const useDesign = () => {
  const context = useContext(DesignContext);
  if (!context) throw new Error('useDesign must be used within a DesignProvider');
  return context;
};

// ============================================================================
// PROVIDER
// ============================================================================

export const DesignProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { tenant, settings: publicSettings, isLoading: tenantLoading } = useTenant();
  // Starts from the last visit's theme, so the first paint has the right colours.
  const [fetched, setFetched] = useState<DesignSettings | null>(() => readSchoolDesign<DesignSettings>());
  const [unavailable, setUnavailable] = useState(false);

  // ✅ Takes settings as a parameter — no stale closure risk
  const applyDesignSettings = useCallback((s: DesignSettings) => {
    const root = document.documentElement;
    const body = document.body;

    // Primary color
    root.style.setProperty('--primary-color', s.primary_color);
    const rgb = hexToRgb(s.primary_color);
    if (rgb) {
      root.style.setProperty(
        '--primary-gradient',
        `linear-gradient(135deg, ${s.primary_color} 0%, ${s.primary_color}80 100%)`
      );
      root.style.setProperty('--primary-shadow', `0 10px 15px -3px ${s.primary_color}25`);
    }

    // Drive the Tailwind `primary` palette from the school's colour.
    primaryScale(s.primary_color).forEach(([shade, channels]) => {
      root.style.setProperty(`--color-primary-${shade}`, channels);
    });

    // Theme: colours, greys, corners and shadows across the app (src/theme/themes.ts).
    // Classic sets nothing, so the stylesheet's own values apply.
    ALL_THEME_VARS.forEach((v) => root.style.removeProperty(v));
    const out = themeOutput(s.theme, s.primary_color, s.secondary_color || DEFAULT_SETTINGS.secondary_color!);
    Object.entries(out.vars).forEach(([k, v]) => root.style.setProperty(k, v));
    let styleTag = document.getElementById('app-theme-css') as HTMLStyleElement | null;
    if (out.css) {
      if (!styleTag) {
        styleTag = document.createElement('style');
        styleTag.id = 'app-theme-css';
        document.head.appendChild(styleTag);
      }
      styleTag.textContent = out.css;
      root.setAttribute('data-app-theme', themeById(s.theme).id);
    } else {
      styleTag?.remove();
      root.removeAttribute('data-app-theme');
    }

    const themeClass = s.theme === 'default' ? 'theme-default' : `theme-${s.theme}`;
    body.className = body.className.replace(/theme-\w+/g, '').trim();
    body.classList.add(themeClass);
    root.className = root.className.replace(/theme-\w+/g, '').trim();
    root.classList.add(themeClass);

    // Typography
    root.style.setProperty(
      '--font-family',
      `'${s.typography}', system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif`
    );
    const fontClass = `font-${s.typography.toLowerCase().replace(/\s+/g, '-')}`;
    body.className = body.className.replace(/font-[\w-]+/g, '').trim();
    body.classList.add(fontClass);

    // Animations
    body.classList.toggle('animations-enabled', s.animations_enabled);
    body.classList.toggle('animations-disabled', !s.animations_enabled);

    // Compact mode
    body.classList.toggle('compact-mode', s.compact_mode);

    // Border radius & shadow
    root.style.setProperty('--border-radius', s.border_radius);
    root.style.setProperty('--shadow-style', s.shadow_style);
  }, []);

  // Fetch the school's theme as soon as the school is known. On a school's own
  // domain that takes a lookup (TenantContext), so fetching once on mount asked
  // with no school, settled on the default blue and kept it through login until
  // the page was refreshed.
  const schoolSlug = tenant?.slug ?? getTenantSlug();
  const waitingForSchool = !schoolSlug && tenantLoading;

  useEffect(() => {
    if (waitingForSchool) return;

    // On the main domain an anonymous visitor has no school, so the backend
    // can only answer 400 "No tenant found". Use the defaults instead.
    if (!schoolSlug && !localStorage.getItem('userData')) {
      // (On a school's own domain it means the lookup failed: not a theme.)
      if (isSchoolSite()) setUnavailable(true);
      else setFetched(DEFAULT_SETTINGS);
      return;
    }

    let current = true;
    // Don't hold a first visit on the loading screen for a slow answer.
    const giveUp = setTimeout(() => setUnavailable(true), 5000);
    api.get('/school-settings/school-settings/')
      .then((data) => {
        if (!current) return;
        setFetched({
          primary_color: data.primary_color || DEFAULT_SETTINGS.primary_color,
          secondary_color: data.secondary_color || DEFAULT_SETTINGS.secondary_color,
          theme: data.theme || DEFAULT_SETTINGS.theme,
          animations_enabled: data.animations_enabled ?? DEFAULT_SETTINGS.animations_enabled,
          compact_mode: data.compact_mode ?? DEFAULT_SETTINGS.compact_mode,
          typography: data.typography || DEFAULT_SETTINGS.typography,
          border_radius: data.border_radius || DEFAULT_SETTINGS.border_radius,
          shadow_style: data.shadow_style || DEFAULT_SETTINGS.shadow_style,
        });
      })
      .catch(() => { if (current) setUnavailable(true); })
      .finally(() => clearTimeout(giveUp));

    return () => {
      current = false;
      clearTimeout(giveUp);
    };
  }, [schoolSlug, waitingForSchool]);

  // Theme not to be had: keep the remembered one, else the school's colours
  // from its public info. The platform's blue is only for the platform.
  const settings = useMemo<DesignSettings | null>(() => {
    if (fetched) return fetched;
    if (!unavailable) return null;
    return {
      ...DEFAULT_SETTINGS,
      primary_color: publicSettings?.primary_color || DEFAULT_SETTINGS.primary_color,
      secondary_color: publicSettings?.secondary_color || DEFAULT_SETTINGS.secondary_color,
    };
  }, [fetched, unavailable, publicSettings]);

  useEffect(() => {
    if (fetched && isSchoolSite()) rememberSchoolDesign(fetched);
  }, [fetched]);

  // Apply whenever settings change, before the browser paints
  useLayoutEffect(() => {
    if (settings) applyDesignSettings(settings);
  }, [settings, applyDesignSettings]);

  const updateSettings = useCallback((newSettings: DesignSettings) => {
    setFetched(newSettings);
  }, []);

  return (
    <DesignContext.Provider value={{ settings, updateSettings, applyDesignSettings }}>
      {children}
    </DesignContext.Provider>
  );
};