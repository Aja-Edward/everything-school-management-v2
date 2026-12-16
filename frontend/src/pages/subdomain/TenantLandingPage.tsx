import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useTenant } from '@/contexts/TenantContext';
import LandingPageService, { TenantLandingPage as LandingData, statDisplayValue } from '@/services/LandingPageService';
import RibbonBanner from '@/components/tenant/RibbonBanner';
import TenantNavbar from '@/components/tenant/TenantNavbar';
import HeroSection from '@/components/tenant/HeroSection';
import TenantFooter from '@/components/tenant/TenantFooter';
import LazyImage from '@/components/tenant/LazyImage';
import { fetchLiveEvents, eventImage, type SchoolEvent } from '@/utils/schoolEvents';
import { readableTextColor, accessibleAccent } from '@/utils/readableTextColor';
import {
  BookOpen, Users, Award, MapPin, Phone, Mail, Calendar,
  ChevronRight, GraduationCap, Star, ArrowRight,
} from 'lucide-react';

const PageLoader = () => (
  <div className="min-h-screen flex items-center justify-center bg-white">
    <div className="flex flex-col items-center gap-4">
      <div className="w-10 h-10 border-2 border-gray-300 border-t-transparent rounded-full animate-spin" />
      <p className="text-sm text-gray-500">Loading school portal…</p>
    </div>
  </div>
);

interface CarouselImage { id: number; image: string; title?: string; description?: string; }
type EventItem = SchoolEvent;

const TenantLandingPage: React.FC = () => {
  const { tenant, settings, isLoading: tenantLoading } = useTenant();

  const [landing, setLanding] = useState<LandingData | null>(null);
  const [activeEvents, setActiveEvents] = useState<EventItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const primaryColor = settings?.primary_color || '#1e40af';
  // The school's colour, darkened only if needed so text in it (and white
  // text on it) reads on white. Icons and decorations keep primaryColor.
  const accent = accessibleAccent(primaryColor, 4.8);
  // The small section labels sit on a pale tint of the colour, not white,
  // so they need a little more contrast.
  const badgeText = accessibleAccent(primaryColor, 5.6);

  useEffect(() => {
    if (tenantLoading) return;

    const cacheKey = `lp_${tenant?.slug}`;
    const CACHE_TTL = 10 * 60 * 1000;

    // Show cached landing data immediately if available
    try {
      const raw = localStorage.getItem(cacheKey);
      if (raw) {
        const { data, ts } = JSON.parse(raw);
        if (Date.now() - ts < CACHE_TTL && data?.landing) {
          setLanding(data.landing);
          setActiveEvents(data.events ?? []);
          setLoading(false);
        }
      }
    } catch {}

    // Merge into the cached copy, since the page and its events arrive apart.
    const saveCache = (patch: { landing?: LandingData; events?: EventItem[] }) => {
      try {
        const prev = JSON.parse(localStorage.getItem(cacheKey) || 'null')?.data ?? {};
        localStorage.setItem(cacheKey, JSON.stringify({ data: { ...prev, ...patch }, ts: Date.now() }));
      } catch {}
    };

    // Always fetch fresh in background (or foreground if no cache). The page
    // shows as soon as its own content arrives; events are fetched on their
    // own and slot in when ready, so a slow events call never holds it up.
    LandingPageService.getPublic().catch(() => null).then(landingData => {
      if (!landingData) {
        if (!landing) { setError('not_published'); }
        setLoading(false);
        return;
      }
      setLanding(landingData);
      setLoading(false);
      saveCache({ landing: landingData });
    }).catch(() => { if (!landing) setError('error'); setLoading(false); });

    fetchLiveEvents().then(evts => {
      setActiveEvents(evts);
      saveCache({ events: evts });
    }).catch(() => {});
  }, [tenantLoading, tenant]);

  /* ── Derived event slots ── */
  const ribbonEvent = activeEvents.find(e => e.display_type === 'ribbon');
  const bannerEvent = activeEvents.find(e => e.display_type === 'banner');
  const carouselEvents = activeEvents.filter(e => e.display_type === 'carousel');

  // Event ribbon takes priority over landing-page ribbon config
  const activeRibbonText = ribbonEvent
    ? (ribbonEvent.ribbon_text || ribbonEvent.title)
    : (landing?.ribbon_enabled && landing.ribbon_text ? landing.ribbon_text : null);
  const activeRibbonSpeed = ribbonEvent?.ribbon_speed ?? landing?.ribbon_speed ?? 'medium';

  // Carousel: event carousel slides take priority, fall back to landing carousel_images
  const effectiveCarousel: CarouselImage[] = carouselEvents.length > 0
    ? carouselEvents.map(e => ({ id: e.id, image: eventImage(e) || '', title: e.title, description: e.subtitle }))
    : (landing?.carousel_images ?? []).map(s => ({ id: s.id, image: s.image, title: s.title, description: s.caption }));

  if (tenantLoading || loading) return <PageLoader />;

  /* Unpublished state: show a soft placeholder */
  if (error === 'not_published' || !landing) {
    // The school's own colour stays; only the text on it adapts.
    const onPrimary = readableTextColor(primaryColor);
    return (
      <main className="min-h-screen flex flex-col items-center justify-center bg-slate-50 px-4">
        <div className="max-w-md text-center">
          <div className="w-20 h-20 rounded-full flex items-center justify-center mx-auto mb-6"
            style={{ backgroundColor: primaryColor, color: onPrimary }}>
            <GraduationCap className="w-10 h-10" aria-hidden="true" />
          </div>
          <h1 className="text-2xl font-bold text-gray-900 mb-3">{tenant?.name ?? 'School Portal'}</h1>
          <p className="text-gray-600 mb-8">Our public website is being set up. Please use the portal to access your account.</p>
          <Link to="/login"
            className="inline-flex items-center gap-2 px-7 py-3 rounded-xl font-semibold"
            style={{ backgroundColor: primaryColor, color: onPrimary }}>
            Go to Portal <ArrowRight className="w-4 h-4" aria-hidden="true" />
          </Link>
        </div>
      </main>
    );
  }

  const enabledSections = landing.sections
    .filter(s => s.is_enabled)
    .sort((a, b) => a.display_order - b.display_order);

  const aboutSection = enabledSections.find(s => s.section_type === 'about');
  const admissionsSection = enabledSections.find(s => s.section_type === 'admissions');
  const contactSection = enabledSections.find(s => s.section_type === 'contact');
  const customSections = enabledSections.filter(s => s.section_type === 'custom');

  // Each stat shows the school's own figure if it typed one, else the live
  // count from its records (so it grows with the school). A stat with
  // neither is left out rather than showing a made-up number.
  const stats = ([
    { icon: <GraduationCap className="w-6 h-6" />, label: landing.stat_1_label, value: statDisplayValue(landing, 1) },
    { icon: <Users className="w-6 h-6" />,         label: landing.stat_2_label, value: statDisplayValue(landing, 2) },
    { icon: <BookOpen className="w-6 h-6" />,      label: landing.stat_3_label, value: statDisplayValue(landing, 3) },
    { icon: <Award className="w-6 h-6" />,         label: landing.stat_4_label, value: statDisplayValue(landing, 4) },
  ] as { icon: React.ReactNode; label: string; value: string }[]).filter(s => s.value);

  return (
    <div className="min-h-screen bg-white font-sans">
      {/* ── Ribbon (event or landing-page config) ── */}
      {activeRibbonText && (
        <div className="fixed top-0 left-0 right-0 z-50">
          <RibbonBanner
            text={activeRibbonText}
            speed={activeRibbonSpeed}
            primaryColor={primaryColor}
          />
        </div>
      )}

      {/* ── Navbar ── */}
      <div>
        <TenantNavbar
          schoolName={tenant?.name ?? ''}
          logo={settings?.logo}
          primaryColor={primaryColor}
          navLinks={landing.nav_links}
          portalLabel="Portal Login" seasonalImage={landing.seasonal?.image_url || undefined}
          ribbonVisible={!!activeRibbonText}
        />
      </div>

      {/* ── Hero ── */}
      <HeroSection
        landing={landing}
        primaryColor={primaryColor}
        schoolName={tenant?.name}
        schoolMotto={settings?.school_motto}
        carouselImages={effectiveCarousel}
        seasonalMessage={landing.seasonal?.message || undefined}
        seasonalImage={landing.seasonal?.image_url || undefined}
        activeBannerEvent={bannerEvent
          ? { title: bannerEvent.title, subtitle: bannerEvent.subtitle, image: eventImage(bannerEvent), cta_text: bannerEvent.cta_text, cta_url: bannerEvent.cta_url }
          : null}
      />

      {/* ── Stats Strip: only the figures the school entered ── */}
      {(landing.stats_enabled ?? true) && stats.length > 0 && (
        <div className="bg-white border-b border-gray-100 shadow-sm">
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6">
            <div className={`grid grid-cols-2 gap-6 ${['', 'md:grid-cols-1', 'md:grid-cols-2', 'md:grid-cols-3', 'md:grid-cols-4'][stats.length]}`}>
              {stats.map((s, i) => (
                <div key={i} className="text-center">
                  <div className="inline-flex items-center justify-center w-12 h-12 rounded-xl mb-2"
                    style={{ backgroundColor: `${primaryColor}18`, color: badgeText }}>
                    {s.icon}
                  </div>
                  <div className="text-2xl font-bold text-gray-900">{s.value}</div>
                  <div className="text-xs text-gray-500 font-medium">{s.label}</div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* ── About Section ── */}
      {aboutSection && (
        <section id="about" className="py-20 bg-white">
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-14 items-center">
              {/* Image */}
              <div className="order-2 lg:order-1">
                {aboutSection.image ? (
                  <div className="relative">
                    <LazyImage
                      src={aboutSection.image}
                      alt={aboutSection.title}
                      containerClassName="w-full rounded-2xl shadow-2xl h-[420px]"
                      className="w-full h-full object-cover"
                    />
                    <div className="absolute -bottom-4 -right-4 w-32 h-32 rounded-2xl opacity-20"
                      style={{ backgroundColor: primaryColor }} />
                  </div>
                ) : (
                  <div className="w-full h-[420px] rounded-2xl flex items-center justify-center"
                    style={{ background: `${primaryColor}44` }}>
                    <GraduationCap className="w-24 h-24 opacity-30" style={{ color: primaryColor }} />
                  </div>
                )}
              </div>
              {/* Text */}
              <div className="order-1 lg:order-2">
                <span className="inline-block text-xs font-semibold uppercase tracking-widest mb-3 px-3 py-1 rounded-full"
                  style={{ backgroundColor: `${primaryColor}18`, color: badgeText }}>
                 About Us
                </span>
                <h2 className="text-3xl sm:text-4xl font-extrabold text-gray-900 mb-4 leading-tight">
                  {aboutSection.title}
                </h2>
                {aboutSection.subtitle && (
                  <p className="text-lg text-gray-600 mb-4 font-medium line-clamp-2">{aboutSection.subtitle}</p>
                )}
                {aboutSection.content && (
                  <p className="text-gray-600 leading-relaxed mb-5 line-clamp-3">{aboutSection.content}</p>
                )}
                <Link to="/about"
                  className="inline-flex items-center gap-2 font-semibold text-sm transition-colors hover:gap-3"
                  style={{ color: accent }}>
                  More about us <ArrowRight className="w-4 h-4" aria-hidden="true" />
                </Link>
              </div>
            </div>
          </div>
        </section>
      )}

      {/* ── Admissions Section ── */}
      {admissionsSection && (
        <section id="admissions" className="py-20 bg-white">
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
            <div className="text-center mb-14">
              <span className="inline-block text-xs font-semibold uppercase tracking-widest mb-3 px-3 py-1 rounded-full"
                style={{ backgroundColor: `${primaryColor}18`, color: badgeText }}>
                Admissions
              </span>
              <h2 className="text-3xl sm:text-4xl font-extrabold text-gray-900 mb-3">{admissionsSection.title}</h2>
              {admissionsSection.subtitle && (
                <p className="text-lg text-gray-500 max-w-2xl mx-auto">{admissionsSection.subtitle}</p>
              )}
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-3 gap-8">
              {/* Main content */}
              <div className="lg:col-span-2 space-y-6">
                {admissionsSection.content && (
                  <div>
                    <p className="text-gray-600 leading-relaxed line-clamp-4">{admissionsSection.content}</p>
                    <Link to="/admissions"
                      className="inline-flex items-center gap-1 text-sm font-semibold mt-3 transition-colors hover:gap-2"
                      style={{ color: accent }}>
                      How to apply <ArrowRight className="w-3.5 h-3.5" aria-hidden="true" />
                    </Link>
                  </div>
                )}
                {admissionsSection.image && (
                  <LazyImage
                    src={admissionsSection.image}
                    alt="Admissions"
                    containerClassName="w-full rounded-2xl shadow-lg h-64"
                    className="w-full h-full object-cover"
                  />
                )}
              </div>

              {/* Info card */}
              <div className="space-y-4">
                <div className="rounded-2xl border border-gray-100 shadow-sm p-6 space-y-4">
                  <h3 className="font-bold text-gray-900 text-lg">Admissions Info</h3>
                  {admissionsSection.admissions_deadline && (
                    <div className="flex items-center gap-3 text-sm">
                      <Calendar className="w-4 h-4 shrink-0" style={{ color: primaryColor }} />
                      <div>
                        <div className="text-gray-500 text-xs">Application Deadline</div>
                        <div className="font-semibold text-gray-800">{admissionsSection.admissions_deadline}</div>
                      </div>
                    </div>
                  )}
                  {admissionsSection.admissions_fee && (
                    <div className="flex items-center gap-3 text-sm">
                      <Star className="w-4 h-4 shrink-0" style={{ color: primaryColor }} />
                      <div>
                        <div className="text-gray-500 text-xs">Application Fee</div>
                        <div className="font-semibold text-gray-800">{admissionsSection.admissions_fee}</div>
                      </div>
                    </div>
                  )}
                  {admissionsSection.admissions_contact_name && (
                    <div className="pt-3 border-t border-gray-100">
                      <div className="text-xs text-gray-500 mb-1">Admissions Contact</div>
                      <div className="font-semibold text-gray-800">{admissionsSection.admissions_contact_name}</div>
                      {admissionsSection.admissions_contact_email && (
                        <a href={`mailto:${admissionsSection.admissions_contact_email}`}
                          className="text-xs mt-0.5 inline-block py-1.5 hover:underline" style={{ color: accent }}>
                          {admissionsSection.admissions_contact_email}
                        </a>
                      )}
                      {admissionsSection.admissions_contact_phone && (
                        <a href={`tel:${admissionsSection.admissions_contact_phone}`}
                          className="text-xs inline-block py-1.5 hover:underline" style={{ color: accent }}>
                          {admissionsSection.admissions_contact_phone}
                        </a>
                      )}
                    </div>
                  )}
                  <Link to="/admissions"
                    className="mt-2 w-full inline-flex items-center justify-center gap-2 px-5 py-3 rounded-xl font-semibold text-sm text-white transition-all hover:opacity-90"
                    style={{ backgroundColor: accent }}>
                    Apply Now <ChevronRight className="w-4 h-4" />
                  </Link>
                </div>
              </div>
            </div>
          </div>
        </section>
      )}

      {/* ── Custom Sections ── */}
      {customSections.map((section, idx) => (
        <section key={section.id} id={`section-${section.id}`}
          className={`py-20 ${idx % 2 === 0 ? 'bg-slate-50' : 'bg-white'}`}>
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-12 items-center">
              <div className={idx % 2 === 0 ? '' : 'order-last'}>
                <span className="inline-block text-xs font-semibold uppercase tracking-widest mb-3 px-3 py-1 rounded-full"
                  style={{ backgroundColor: `${primaryColor}18`, color: badgeText }}>
                  {section.subtitle || 'Info'}
                </span>
                <h2 className="text-3xl font-extrabold text-gray-900 mb-4">{section.title}</h2>
                {section.content && (
                  <>
                    <p className="text-gray-600 leading-relaxed line-clamp-3">{section.content}</p>
                    <Link to={`/contact`}
                      className="inline-flex items-center gap-1 text-sm font-semibold mt-3 transition-colors hover:gap-2"
                      style={{ color: accent }}>
                      Ask us about this <ArrowRight className="w-3.5 h-3.5" aria-hidden="true" />
                    </Link>
                  </>
                )}
              </div>
              {section.image && (
                <div className={idx % 2 === 0 ? 'order-last' : ''}>
                  <LazyImage
                    src={section.image}
                    alt={section.title}
                    containerClassName="w-full rounded-2xl shadow-xl h-80"
                    className="w-full h-full object-cover"
                  />
                </div>
              )}
            </div>
          </div>
        </section>
      ))}

      {/* ── Contact Section ── */}
      {contactSection && (
        <section id="contact" className="py-20 bg-slate-50">
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
            <div className="text-center mb-14">
              <span className="inline-block text-xs font-semibold uppercase tracking-widest mb-3 px-3 py-1 rounded-full"
                style={{ backgroundColor: `${primaryColor}18`, color: badgeText }}>
                Contact Us
              </span>
              <h2 className="text-3xl sm:text-4xl font-extrabold text-gray-900 mb-3">{contactSection.title}</h2>
              {contactSection.subtitle && (
                <p className="text-gray-500 max-w-xl mx-auto line-clamp-2">{contactSection.subtitle}</p>
              )}
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-6 max-w-4xl mx-auto">
              {contactSection.contact_address && (
                <div className="text-center p-6 bg-white rounded-2xl shadow-sm border border-gray-100 hover:shadow-md transition-shadow">
                  <div className="w-12 h-12 rounded-xl mx-auto mb-4 flex items-center justify-center"
                    style={{ backgroundColor: `${primaryColor}18` }}>
                    <MapPin className="w-5 h-5" style={{ color: primaryColor }} />
                  </div>
                  <h3 className="font-semibold text-gray-900 mb-2">Address</h3>
                  <p className="text-gray-500 text-sm line-clamp-2">{contactSection.contact_address}</p>
                </div>
              )}
              {contactSection.contact_phone && (
                <div className="text-center p-6 bg-white rounded-2xl shadow-sm border border-gray-100 hover:shadow-md transition-shadow">
                  <div className="w-12 h-12 rounded-xl mx-auto mb-4 flex items-center justify-center"
                    style={{ backgroundColor: `${primaryColor}18` }}>
                    <Phone className="w-5 h-5" style={{ color: primaryColor }} />
                  </div>
                  <h3 className="font-semibold text-gray-900 mb-2">Phone</h3>
                  <a href={`tel:${contactSection.contact_phone}`}
                    className="text-sm font-medium transition-colors hover:opacity-80"
                    style={{ color: accent }}>
                    {contactSection.contact_phone}
                  </a>
                  {contactSection.contact_hours && (
                    <p className="text-xs text-gray-500 mt-1">{contactSection.contact_hours}</p>
                  )}
                </div>
              )}
              {contactSection.contact_email && (
                <div className="text-center p-6 bg-white rounded-2xl shadow-sm border border-gray-100 hover:shadow-md transition-shadow">
                  <div className="w-12 h-12 rounded-xl mx-auto mb-4 flex items-center justify-center"
                    style={{ backgroundColor: `${primaryColor}18` }}>
                    <Mail className="w-5 h-5" style={{ color: primaryColor }} />
                  </div>
                  <h3 className="font-semibold text-gray-900 mb-2">Email</h3>
                  <a href={`mailto:${contactSection.contact_email}`}
                    className="text-sm font-medium transition-colors hover:opacity-80 break-all"
                    style={{ color: accent }}>
                    {contactSection.contact_email}
                  </a>
                </div>
              )}
            </div>

            <div className="text-center mt-10">
              <Link to="/contact"
                className="inline-flex items-center gap-2 px-7 py-3 rounded-xl font-semibold text-white transition-all hover:opacity-90"
                style={{ backgroundColor: accent }}
              >
                Full Contact Page <ArrowRight className="w-4 h-4" />
              </Link>
            </div>
          </div>
        </section>
      )}

      {/* ── Footer ── */}
      <TenantFooter
        landing={landing}
        schoolName={tenant?.name ?? ''}
        logo={settings?.logo}
        primaryColor={primaryColor}
        contactSection={contactSection}
      />
    </div>
  );
};

export default TenantLandingPage;
