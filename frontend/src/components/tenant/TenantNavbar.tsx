import React, { useState, useEffect } from 'react';
import { cloudinaryImage } from '@/utils/cloudinaryImage';
import { accessibleAccent } from '@/utils/readableTextColor';
import SeasonalHat from './SeasonalHat';
import { Link, useLocation } from 'react-router-dom';
import { Menu, X, GraduationCap } from 'lucide-react';
import type { NavigationLink } from '@/services/LandingPageService';

interface TenantNavbarProps {
  schoolName: string;
  logo?: string;
  primaryColor?: string;
  navLinks: NavigationLink[];
  portalLabel?: string;
  ribbonVisible?: boolean;
  /** The platform's seasonal image (a Santa hat…), hung on the Portal button.
   *  Desktop only: on phones that button is inside the closed menu, so the
   *  hero hangs the image on its seasonal message instead. */
  seasonalImage?: string;
}

const TenantNavbar: React.FC<TenantNavbarProps> = ({
  schoolName,
  logo,
  primaryColor = '#1e40af',
  navLinks,
  portalLabel = 'Portal',
  ribbonVisible = false,
  seasonalImage,
}) => {
  const [scrolled, setScrolled] = useState(false);
  const [open, setOpen] = useState(false);
  const location = useLocation();

  useEffect(() => {
    // App.css gives html and body height: 100% with overflow-x: hidden, which
    // makes <body> the element that scrolls: window.scrollY stays 0 and the
    // window gets no scroll event. Listening in the capture phase catches the
    // scroll of whichever element it is, and reading all three covers both.
    const handler = () => {
      const y = Math.max(window.scrollY, document.documentElement.scrollTop, document.body.scrollTop);
      setScrolled(y > 20);
    };
    handler();
    document.addEventListener('scroll', handler, { capture: true, passive: true });
    return () => document.removeEventListener('scroll', handler, { capture: true });
  }, []);

  useEffect(() => setOpen(false), [location]);

  const enabledLinks = navLinks.filter((l) => l.is_enabled);
  // White text on the school's colour, and the colour as text on white.
  const buttonColor = accessibleAccent(primaryColor);
  const linkAccent = accessibleAccent(primaryColor, 4.8);

  // Solid once scrolled (or with the phone menu open). At the top it sits on
  // the hero's photo, so a dark fade behind it keeps the white text readable
  // whatever the photo is.
  const solid = scrolled || open;
  const navBg = solid
    ? 'bg-white/95 backdrop-blur-md shadow-lg'
    : 'bg-gradient-to-b from-black/60 via-black/30 to-transparent';

  const textColor = solid ? 'text-gray-800' : 'text-white drop-shadow-[0_1px_3px_rgba(0,0,0,0.8)]';
  const hoverColor = solid ? 'hover:text-[var(--nav-accent)]' : 'hover:text-white/80';
  const isCurrent = (url: string) => url === location.pathname;

  return (
    <nav
      className={`fixed left-0 right-0 z-40 transition-all duration-300 ${navBg} ${ribbonVisible ? 'top-9' : 'top-0'}`}
      style={{ '--nav-accent': linkAccent } as React.CSSProperties}
    >
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="flex items-center justify-between h-16 md:h-20">
          {/* Logo + Name */}
          <Link to="/" className="flex items-center gap-3 min-w-0">
            {logo ? (
              // On a white disc: many logos are line art with no background,
              // which disappears on the school's colour or a dark photo.
              <img
                src={cloudinaryImage(logo, 96)}
                // The school's name is written right beside it.
                alt=""
                width={40}
                height={40}
                className="h-10 w-10 shrink-0 object-contain rounded-full bg-white p-0.5 shadow-md"
              />
            ) : (
              <div
                className="h-10 w-10 rounded-full flex items-center justify-center"
                style={{ backgroundColor: primaryColor }}
              >
                <GraduationCap className="w-5 h-5 text-white" />
              </div>
            )}
            <span
              // School names are often long: on phones the name gets what the
              // menu button leaves; on wider screens up to half the bar.
              className={`font-bold text-base sm:text-lg md:text-xl truncate max-w-[calc(100vw-9rem)] md:max-w-[22rem] lg:max-w-[28rem] ${textColor}`}
              title={schoolName}
            >
              {schoolName}
            </span>
          </Link>

          {/* Desktop links */}
          <div className="hidden md:flex items-center gap-1 shrink-0">
            {enabledLinks.map((link) =>
              link.link_type === 'external' ? (
                <a
                  key={link.id}
                  href={link.url}
                  target={link.open_in_new_tab ? '_blank' : undefined}
                  rel="noopener noreferrer"
                  className={`px-4 py-2 text-sm font-medium rounded-lg transition-colors ${textColor} ${hoverColor}`}
                >
                  {link.label}
                </a>
              ) : (
                <Link
                  key={link.id}
                  to={link.url}
                  aria-current={isCurrent(link.url) ? 'page' : undefined}
                  className={`px-4 py-2 text-sm rounded-lg transition-colors ${textColor} ${hoverColor} ${
                    isCurrent(link.url) ? 'font-semibold underline decoration-2 underline-offset-8' : 'font-medium'
                  }`}
                >
                  {link.label}
                </Link>
              )
            )}
            <Link
              to="/login"
              className="relative ml-2 px-5 py-2 rounded-xl text-sm font-semibold text-white shadow-md transition-all duration-200 hover:opacity-90 hover:shadow-lg active:scale-95"
              style={{ backgroundColor: buttonColor }}
            >
              {portalLabel}
              {seasonalImage && <SeasonalHat src={seasonalImage} className="-top-5 -right-4 w-10 h-10" />}
            </Link>
          </div>

          {/* Mobile hamburger */}
          <button
            className={`md:hidden shrink-0 p-2 rounded-lg transition-colors ${textColor}`}
            onClick={() => setOpen(!open)}
            aria-label="Toggle menu"
          >
            {open ? <X className="w-6 h-6" /> : <Menu className="w-6 h-6" />}
          </button>
        </div>
      </div>

      {/* Mobile menu */}
      {open && (
        <div className="md:hidden bg-white border-t border-gray-100 shadow-lg">
          <div className="px-4 py-3 space-y-1">
            {enabledLinks.map((link) =>
              link.link_type === 'external' ? (
                <a
                  key={link.id}
                  href={link.url}
                  target={link.open_in_new_tab ? '_blank' : undefined}
                  rel="noopener noreferrer"
                  className="block px-3 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 rounded-lg"
                >
                  {link.label}
                </a>
              ) : (
                <Link
                  key={link.id}
                  to={link.url}
                  className="block px-3 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 rounded-lg"
                >
                  {link.label}
                </Link>
              )
            )}
            <Link
              to="/login"
              className="relative block mt-2 px-3 py-2 text-sm font-semibold text-white text-center rounded-xl"
              style={{ backgroundColor: buttonColor }}
            >
              {portalLabel}
            </Link>
          </div>
        </div>
      )}
    </nav>
  );
};

export default TenantNavbar;
