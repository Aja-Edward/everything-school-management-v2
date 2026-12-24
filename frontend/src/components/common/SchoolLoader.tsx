import React from 'react';
import { isSchoolSite } from '@/contexts/TenantContext';
import { readSchoolBrand } from '@/utils/schoolBrand';

/**
 * Full-page loading screen: the school's logo over a spinner in its colour, or
 * just the spinner where no school is remembered (grey on a school's site,
 * whose colour is not known yet). index.html draws the same
 * thing before the app starts, so keep the two alike.
 */
const SchoolLoader: React.FC<{ label?: string }> = ({ label }) => {
  const brand = readSchoolBrand();
  return (
    <div className="min-h-screen flex flex-col items-center justify-center gap-5 bg-white dark:bg-gray-950">
      {brand?.logo && (
        <img
          src={brand.logo}
          alt={brand.name}
          className="w-16 h-16 object-contain"
          onError={e => { e.currentTarget.style.display = 'none'; }}
        />
      )}
      <div
        className="w-8 h-8 border-2 border-blue-600 rounded-full animate-spin"
        style={{ borderColor: brand?.color || (isSchoolSite() ? '#9ca3af' : undefined), borderTopColor: 'transparent' }}
      />
      {label && <p className="text-sm text-gray-600 dark:text-gray-400">{label}</p>}
    </div>
  );
};

export default SchoolLoader;
