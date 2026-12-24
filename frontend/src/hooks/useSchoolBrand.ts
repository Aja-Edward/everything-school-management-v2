import { useMemo } from 'react';
import { useTenant } from '@/contexts/TenantContext';
import { useSettings } from '@/contexts/SettingsContext';
import { getAbsoluteUrl } from '@/utils/urlUtils';
import { SchoolBrand } from '@/utils/schoolBrand';

/**
 * The current school's branding, signed in or not. The full settings need a
 * login, so the public tenant info fills in whatever they lack. Null on the
 * platform's own site and until the school is known.
 */
export function useSchoolBrand(): SchoolBrand | null {
  const { tenant, settings: publicSettings } = useTenant();
  const { settings } = useSettings();

  return useMemo(() => {
    if (!tenant) return null;
    return {
      name: tenant.name,
      logo: getAbsoluteUrl(settings?.logo || publicSettings?.logo),
      favicon: getAbsoluteUrl(settings?.favicon || publicSettings?.favicon),
      color: settings?.primaryColor || publicSettings?.primary_color || '',
    };
  }, [tenant, settings, publicSettings]);
}
