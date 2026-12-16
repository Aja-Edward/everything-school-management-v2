import React from 'react';
import { cloudinaryImage } from '@/utils/cloudinaryImage';

/**
 * The platform's seasonal image (a Santa hat, a moon and star), hung tilted
 * on the corner of whatever it sits in; that element needs `relative`.
 * Decoration only: hidden from screen readers and never in the way of a click.
 */
const SeasonalHat: React.FC<{ src: string; className: string }> = ({ src, className }) => (
  <img
    src={cloudinaryImage(src, 80)}
    alt=""
    aria-hidden="true"
    width={40}
    height={40}
    loading="lazy"
    decoding="async"
    draggable={false}
    className={`pointer-events-none select-none absolute object-contain rotate-[18deg] drop-shadow ${className}`}
  />
);

export default SeasonalHat;
