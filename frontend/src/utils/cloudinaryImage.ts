// Ask Cloudinary for an image at the size it is shown, in the best format the
// browser takes (AVIF or WebP), instead of the file exactly as it was
// uploaded. Schools upload photos straight from phones and cameras: one of
// God's Treasure's carousel slides was a 2.4 MB PNG. Nothing needs uploading
// again: Cloudinary makes and caches each version on first request.
//
// Anything that isn't a plain Cloudinary upload URL, or that already asks for
// a transformation, comes back unchanged.

const UPLOAD = '/image/upload/';

/** Widths we ask for, so Cloudinary caches a few versions, not one per screen. */
const STEPS = [320, 480, 640, 800, 1024, 1280, 1600, 1920];

export function cloudinaryImage(url: string | undefined | null, width: number): string {
  if (!url) return url ?? '';
  const at = url.indexOf(UPLOAD);
  if (at === -1 || !/^https:\/\/res\.cloudinary\.com\//.test(url)) return url;
  const rest = url.slice(at + UPLOAD.length);
  // A version (v123…) or a public id comes next; anything else is already a
  // transformation, which we leave alone.
  const first = rest.split('/')[0];
  if (first.includes(',') || /^[a-z]{1,3}_/.test(first)) return url;
  const w = STEPS.find((s) => s >= width) ?? STEPS[STEPS.length - 1];
  return `${url.slice(0, at + UPLOAD.length)}f_auto,q_auto,c_limit,w_${w}/${rest}`;
}

/** Width in device pixels for an image `cssWidth` wide (defaults to the screen's width). */
export function screenWidth(cssWidth?: number): number {
  if (typeof window === 'undefined') return 1280;
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  return Math.ceil((cssWidth ?? window.innerWidth) * dpr);
}
