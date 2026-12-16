import React, { useLayoutEffect, useRef, useState } from 'react';

interface RibbonBannerProps {
  text: string;
  speed?: 'slow' | 'medium' | 'fast';
  primaryColor?: string;
}

// How far the text moves each second. The speed used to be a fixed time for
// one loop of eight copies, so the longer the message the faster it ran: a
// 70-character message on "slow" moved about 110px a second, too fast to
// read. Fixing the distance per second keeps every message readable.
const PIXELS_PER_SECOND = { slow: 30, medium: 45, fast: 70 };

const SEPARATOR = '   ✦   ';

const RibbonBanner: React.FC<RibbonBannerProps> = ({
  text,
  speed = 'medium',
  primaryColor = '#1e40af',
}) => {
  const halfRef = useRef<HTMLSpanElement>(null);
  const [duration, setDuration] = useState<number | null>(null);
  // Enough copies that one half is wider than the screen, so no gap shows.
  const half = Array(8).fill(text).join(SEPARATOR) + SEPARATOR;

  useLayoutEffect(() => {
    const el = halfRef.current;
    if (!el) return;
    // The track moves by one half's width per loop, so the loop takes that
    // width divided by the speed. Measured again if the width changes (fonts
    // loading, a resize).
    const measure = () => setDuration(el.offsetWidth / PIXELS_PER_SECOND[speed]);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [half, speed]);

  return (
    <div
      className="ribbon w-full overflow-hidden py-2 z-50"
      style={{ backgroundColor: primaryColor }}
      // Read by screen readers once, not as eight scrolling copies.
      aria-label={text}
      role="marquee"
    >
      <style>{`
        @keyframes ribbon-scroll {
          0%   { transform: translateX(0); }
          100% { transform: translateX(-50%); }
        }
        .ribbon-track {
          display: flex;
          width: max-content;
          white-space: nowrap;
          animation-name: ribbon-scroll;
          animation-timing-function: linear;
          animation-iteration-count: infinite;
        }
        /* Hold still while someone is reading it, or touching it on a phone. */
        .ribbon:hover .ribbon-track,
        .ribbon:active .ribbon-track { animation-play-state: paused; }
        @media (prefers-reduced-motion: reduce) {
          .ribbon-track { animation: none; }
        }
      `}</style>
      <div
        className="ribbon-track"
        aria-hidden="true"
        // Not started until measured, so it never runs at a wrong speed.
        style={{ animationDuration: duration ? `${duration}s` : undefined, animationPlayState: duration ? undefined : 'paused' }}
      >
        <span ref={halfRef} className="text-white text-sm font-semibold tracking-wide">{half}</span>
        <span className="text-white text-sm font-semibold tracking-wide">{half}</span>
      </div>
    </div>
  );
};

export default RibbonBanner;
