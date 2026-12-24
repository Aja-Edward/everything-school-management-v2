import { useEffect } from 'react';
import { useFavicon } from '../hooks/useFavicon';
import { useSchoolBrand } from '../hooks/useSchoolBrand';
import { rememberSchoolBrand } from '../utils/schoolBrand';

/**
 * Shows the school's icon (its logo if it has no favicon) and remembers its
 * branding for the next visit. Until the school is known, and on the platform's
 * own site, the icon index.html chose stays.
 */
const FaviconUpdater: React.FC = () => {
  const brand = useSchoolBrand();

  useFavicon(brand?.favicon || brand?.logo);

  useEffect(() => {
    if (brand) rememberSchoolBrand(brand);
  }, [brand]);

  return null;
};

export default FaviconUpdater;
