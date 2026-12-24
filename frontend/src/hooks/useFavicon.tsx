import { useEffect } from 'react';

/** Points the tab icon at `url`. Does nothing while there is no url. */
export const useFavicon = (url?: string) => {
  useEffect(() => {
    if (!url) return;

    // Already showing it (index.html sets the remembered icon): leave it alone.
    const current = document.querySelector<HTMLLinkElement>('link[rel="icon"]');
    if (current?.getAttribute('href') === url) return;

    document.querySelectorAll('link[rel*="icon"]').forEach(link => link.remove());
    for (const rel of ['icon', 'apple-touch-icon']) {
      const link = document.createElement('link');
      link.rel = rel;
      link.href = url;
      document.head.appendChild(link);
    }
  }, [url]);
};
