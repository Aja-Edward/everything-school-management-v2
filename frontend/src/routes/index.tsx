import ProtectedRoute from '@/components/ProtectedRoute';
import { useEffect } from 'react';
import { toast } from 'react-toastify';
import { UserRole } from '@/types/types';
import { createBrowserRouter, Outlet, Navigate } from 'react-router-dom';
import ErrorBoundary from './../components/ErrorBoundary';
import { AuthProvider } from './../hooks/useAuth';
import { AuthLostProvider } from './../components/common/AuthLostProvider';
import { GlobalThemeProvider } from '@/contexts/GlobalThemeContext';
import { isSchoolSite, TenantProvider, useTenant } from '@/contexts/TenantContext';
import { PromotionThresholdProvider } from "@/contexts/PromotionThresholdContext";
import { SettingsProvider } from '@/contexts/SettingsContext';
import { DesignProvider, useDesign } from '@/contexts/DesignContext';
import ThemeProvider from '@/components/ThemeProvider';
import FaviconUpdater from '@/components/FaviconUpdater';
import TitleManager from '@/components/TitleManager';
import MetaTagManager from '@/components/MetaTagManager';
import SchoolLoader from '@/components/common/SchoolLoader';
import MetaPixel from '@/components/MetaPixel';
import ClarityGuard from '@/components/ClarityGuard';
import { lazy, Suspense } from 'react';
import Navbar from '@/components/home/Nav';
import Footer from '@/components/home/Footer';
import WhatsAppButton from '@/components/home/WhatsAppButton';
import AffiliateButton from '@/components/home/AffiliateButton';
import TeacherDashboardRoute from './../pages/teacher/TeacherDashboardRoute';
import StationService from '@/services/StationService';


// Loading component
const PageLoader = () => <SchoolLoader />;

// Pages that call useTranslation() — i18next is only downloaded and
// initialised when one of them is opened, keeping it off the marketing pages.
const lazyWithI18n = <T extends React.ComponentType<any>>(load: () => Promise<{ default: T }>) =>
  lazy(() => import('@/i18n').then((m) => m.initI18n()).then(load));

// Only the admin classroom pages use it, so it stays out of the entry chunk.
const ClassroomProvider = lazy(() =>
  import('@/contexts/ClassroomContext').then((m) => ({ default: m.ClassroomProvider })));

// Lazy load all components
// Public/Marketing pages (Main Domain)
const Home = lazy(() => import('./../pages/Landing'));
const School_Activities = lazy(() => import('./../pages/School_Activities'));
const About = lazy(() => import('./../pages/About'));
const HowToApplyPage = lazy(() => import('./../pages/HowToApplyPage'));
const BookDemoPage = lazy(() => import('./../pages/BookDemoPage'));
const ReviewFormPage = lazy(() => import('./../pages/ReviewFormPage'));
const SchoolLoginFinderPage = lazy(() => import('./../pages/SchoolLoginFinderPage'));
const AffiliateSignupPage = lazy(() => import('./../pages/AffiliateSignupPage'));
const AffiliateVerifyPage = lazy(() => import('./../pages/AffiliateVerifyPage'));
const NotFound = lazy(() => import('./../pages/NotFound'));

// Onboarding pages (Main Domain)
const SchoolRegistrationPage = lazy(() => import('./../pages/onboarding/SchoolRegistrationPage'));
const ServiceSelectionPage = lazy(() => import('./../pages/onboarding/ServiceSelectionPage'));
const RegistrationCompletePage = lazy(() => import('./../pages/onboarding/RegistrationCompletePage'));
const SetupPage = lazy(() => import('./../pages/onboarding/SetupPage'));

// Auth pages (Subdomain)
const SubdomainLandingPage = lazy(() => import('./../pages/subdomain/LandingPage'));
const SubdomainLoginPage = lazy(() => import('./../pages/subdomain/LoginPage'));
const EmailVerification = lazy(() => import('./../pages/EmailVerification'));

// Tenant public-facing landing pages (Subdomain)
const TenantLandingPage = lazy(() => import('./../pages/subdomain/TenantLandingPage'));
const TenantAboutPage = lazy(() => import('./../pages/subdomain/TenantAboutPage'));
const TenantAdmissionsPage = lazy(() => import('./../pages/subdomain/TenantAdmissionsPage'));
const TenantContactPage = lazy(() => import('./../pages/subdomain/TenantContactPage'));
const PlatformContact = lazy(() => import('./../components/contact/PlatformContact'));
const TenantSchoolActivitiesPage = lazy(() => import('./../pages/subdomain/TenantSchoolActivitiesPage'));

// Dashboard pages (Subdomain - Protected)
const StudentDashboard = lazy(() => import('./../pages/student/Dashboard'));
const StudentCBTExamPage = lazy(() => import('./../pages/student/CBTExamPage'));
const AdminInvigilationPage = lazy(() => import('./../pages/cbt/InvigilationPage'));
const TeacherInvigilationPage = lazy(() =>
  import('./../pages/cbt/InvigilationPage').then((m) => ({ default: m.TeacherInvigilationPage })));
const StationPage = lazy(() => import('./../pages/station/StationPage'));
const StationStaffPage = lazy(() => import('./../pages/station/StationStaffPage'));
const StationBoardPage = lazy(() => import('./../pages/station/StationBoardPage'));
const ParentDashboard = lazy(() => import('./../pages/parent/Dashboard'));
const PromotionDashboard = lazy(() => import('./../pages/admin/Promotiondashboard'));

// Teacher pages
const TeacherDashboard = lazy(() => import('./../pages/teacher/Dashboard'));
const StaffActivityLogPage = lazy(() => import('./../pages/teacher/StaffActivityLogPage'));
const TeacherProfile = lazy(() => import('./../pages/teacher/Profile'));
const TeacherClasses = lazy(() => import('./../pages/teacher/Classes'));
const TeacherAttendance = lazy(() => import('./../pages/teacher/Attendance'));
const TeacherStudents = lazy(() => import('./../pages/teacher/Students'));
const TeacherStudentProfile = lazy(() => import('./../pages/teacher/StudentProfile'));
const TeacherStudentsList = lazy(() => import('./../pages/teacher/StudentsList'));
const TeacherExams = lazy(() => import('./../pages/teacher/Exams'));
const TeacherResults = lazy(() => import('./../pages/teacher/Results'));
const TeacherSchedule = lazy(() => import('./../pages/teacher/Schedule'));
const TeacherAssignments = lazy(() => import('./../pages/teacher/Assignments'));
const TeacherMessages = lazy(() => import('./../pages/teacher/Messages'));
const TeacherSubjects = lazy(() => import('./../pages/teacher/Subjects'));
const TeacherSubjectDetail = lazy(() => import('./../pages/teacher/SubjectDetail'));
const TeacherBio = lazy(() => import('./../components/dashboards/teacher/PublicTeacherBio'));

// Admin pages
const AdminLayout = lazy(() => import('./../components/layouts/AdminLayout'));
const AdminDashboardContentLoader = lazy(() => import('./../pages/admin/AdminDashboardContentLoader'));
const StudentList = lazy(() => import('./../pages/admin/AdminStudentList'));
const AdminLoginPage = lazyWithI18n(() => import('./../pages/AdminLoginPage'));
const BulkUploadPage = lazy(() => import('./../pages/admin/BulkUploadPage'));
const ParentBulkUploadPage = lazy(() => import('./../pages/admin/ParentBulkUploadPage'))
const StudentDetailView = lazy(() => import('./../components/dashboards/admin/StudentDetailView'));
const AddStudentForm = lazy(() => import('./../pages/admin/AddStudentForm'));
const EditStudentForm = lazy(() => import('./../components/dashboards/admin/EditStudentForm'));
const AdminClassroomManagement = lazy(() => import('./../pages/admin/AdminClassroomManagement'));
const ClassroomDetailPage = lazy(() => import('./../pages/admin/ClassroomDetailPage'));
const AdminSubjectManagement = lazy(() => import('./../pages/admin/AdminSubjectManagement'));
const AdminExamsManagement = lazy(() => import('./../pages/admin/AdminExamsManagement'));
const AdminLessonAttendanceViewManagement = lazy(() => import ('./../components/dashboards/admin/AdminLessonAttendanceView'))
const AdminExamScheduleManagement = lazy(() => import('./../pages/admin/AdminExamScheduleManagement'));
const AdminLessonsManagement = lazy(() => import('./../pages/admin/AdminLessonsManagement'));
const AdminAtendanceMangement = lazy(() => import('./../pages/admin/AdminAttendanceView'));
const AdminGateTrackerManagement = lazy(() => import('./../pages/admin/GateTrackerView'));
const AdminResultManagement = lazy(() => import('./../pages/admin/AdminResultManagement'));
const AllTeachers = lazy(() => import('./../pages/admin/AllTeachers'));
const TeacherBulkUploadPage = lazy(() => import('./../pages/admin/TeacherBulkUploadPage'));
const StaffActivitiesPage = lazy(() => import('./../pages/admin/StaffActivitiesPage'));
const PerformanceAppraisalPage = lazy(() => import('./../pages/admin/PerformanceAppraisalPage'));
const StaffNotesPage = lazy(() => import('./../pages/admin/StaffNotesPage'));
const ProfessionalDevelopmentAdminPage = lazy(() => import('./../pages/admin/ProfessionalDevelopmentAdminPage'));
const AddTeacherForm = lazy(() => import('./../pages/admin/AddTeacherForm'));
const AllParents = lazy(() => import('./../pages/admin/AllParents'));
const AddParentForm = lazy(() => import('./../pages/admin/AddParentForm'));
const AllAdmins = lazy(() => import('./../pages/admin/AllAdmins'));
const AddAdminForm = lazy(() => import('./../pages/admin/AddAdminForm'));
const SettingsPage = lazyWithI18n(() => import('./../pages/admin/Settings'));
const MessageManagement = lazy(() => import('./../components/dashboards/admin/MessageManagement'));
const PasswordRecovery = lazy(() => import('./../pages/admin/PasswordRecovery'));
const StudentResultDetail = lazy(() => import('./../components/dashboards/admin/StudentResultDetail'));
const AdminTokenGenerator = lazy(() => import('./../pages/admin/TokenGenerator'));
const AdminRemarksAndSignatureManager = lazy(() => import('./../pages/admin/AdminRemarksAndSignatureManager'));

// Billing pages
const FeePayments = lazy(() => import('./../pages/admin/FeePayments'));
const BillingDashboard = lazy(() => import('./../pages/admin/billing/Billing'));
const GenerateInvoice = lazy(() => import('./../pages/admin/billing/GenerateInvoice'));
const InvoiceDetail = lazy(() => import('./../pages/admin/billing/InvoiceDetail'));
const PaymentCallback = lazy(() => import('./../pages/admin/billing/PaymentCallback'));

// Advanced Exam Features (EXAM-003)
const QuestionBankManager = lazy(() => import('./../components/dashboards/admin/QuestionBankManager'));
const ExamTemplateManager = lazy(() => import('./../components/dashboards/admin/ExamTemplateManager'));
const ExamReviewManager = lazy(() => import('./../components/dashboards/admin/ExamReviewManager'));

// Platform Admin pages
const PendingPayments = lazy(() => import('./../pages/platform-admin/PendingPayments'));
const PlatformAdminLoginPage = lazy(() => import('./../pages/platform-admin/LoginPage'));

// Super Admin (Platform level)
const SuperAdminPage = lazy(() => import('./../pages/SuperAdminDashbaord'));

// Error element
const RouteErrorElement = () => (
  <div className="min-h-screen flex items-center justify-center bg-gray-50 dark:bg-gray-950 px-4">
    <div className="max-w-md w-full bg-white dark:bg-gray-900 rounded-xl p-8 border border-gray-200 dark:border-gray-800 text-center">
      <h1 className="text-xl font-semibold text-gray-900 dark:text-white mb-2">Something went wrong</h1>
      <p className="text-sm text-gray-500 dark:text-gray-400 mb-6">
        We encountered an error while loading this page.
      </p>
      <div className="space-y-3">
        <button
          onClick={() => window.location.href = '/'}
          className="w-full bg-blue-600 hover:bg-blue-700 text-white py-2.5 rounded-lg text-sm font-medium transition-colors"
        >
          Go Home
        </button>
        <button
          onClick={() => window.location.reload()}
          className="w-full bg-gray-100 dark:bg-gray-800 text-gray-700 dark:text-gray-300 py-2.5 rounded-lg text-sm font-medium hover:bg-gray-200 dark:hover:bg-gray-700 transition-colors"
        >
          Retry
        </button>
      </div>
    </div>
  </div>
);

// Wrapper for lazy components
const LazyWrapper = ({ children }: { children: React.ReactNode }) => (
  <Suspense fallback={<PageLoader />}>
    {children}
  </Suspense>
);

// On a first visit to a school's site, waits for its theme rather than showing
// the page in the platform's blue. Later visits start from the remembered one.
const SchoolThemeGate = ({ children }: { children: React.ReactNode }) => {
  const { settings } = useDesign();
  return !settings && isSchoolSite() ? <PageLoader /> : <>{children}</>;
};

// Root layout with providers
const RootLayout = () => {
  useEffect(() => {
    const handleNotification = (e: Event) => {
      const { type, message } = (e as CustomEvent).detail;
      if (type === 'warning') toast.warning(message);
      else if (type === 'error') toast.error(message);
      else toast.info(message);
    };

    window.addEventListener('auth:notification', handleNotification);
    return () => window.removeEventListener('auth:notification', handleNotification);
  }, []); 
  return (
  <TenantProvider>              {/* ← DesignProvider needs to know the school */}
    <DesignProvider>            {/* ← must be OUTSIDE GlobalThemeProvider */}
      <GlobalThemeProvider>     {/* ← calls useDesign(), so needs DesignProvider above */}
        <AuthProvider>
          <SettingsProvider>
            <AuthLostProvider>
              <ThemeProvider>
                <FaviconUpdater />  
                <TitleManager />
                <MetaTagManager />
                <MetaPixel />
                <ClarityGuard />
                <ErrorBoundary>
                  <SchoolThemeGate>
                    <Outlet />
                  </SchoolThemeGate>
                </ErrorBoundary>
              </ThemeProvider>
            </AuthLostProvider>
          </SettingsProvider>
        </AuthProvider>
      </GlobalThemeProvider>
    </DesignProvider>
  </TenantProvider>
);
}
// Main domain layout with Navbar and Footer (for marketing pages). A school's
// own subdomain or domain has no use for these pages, so it goes to its own
// homepage instead.
const MainDomainLayout = () => {
  const { isSubdomain, isLoading } = useTenant();
  if (isLoading) return <PageLoader />;
  if (isSubdomain) return <Navigate to="/" replace />;
  return (
    <>
      <Navbar />
      <Outlet />
      <Footer />
      <WhatsAppButton />
    </>
  );
};

// Component to render Home only on main domain, show tenant landing page on subdomain
const HomeOrRedirect = () => {
  const { isSubdomain, isLoading } = useTenant();

  if (isLoading) return <PageLoader />;

  if (isSubdomain) {
    return <LazyWrapper><TenantLandingPage /></LazyWrapper>;
  }

  return (
    <>
      <Navbar />
      <LazyWrapper><Home /></LazyWrapper>
      <Footer />
      <AffiliateButton />
      <WhatsAppButton />
    </>
  );
};

// Subdomain-aware route: shows tenant page on subdomain, platform page on main domain
const AboutRoute = () => {
  const { isSubdomain, isLoading } = useTenant();
  if (isLoading) return <PageLoader />;
  if (isSubdomain) return <LazyWrapper><TenantAboutPage /></LazyWrapper>;
  return (
    <>
      <Navbar />
      <LazyWrapper><About /></LazyWrapper>
      <Footer />
      <WhatsAppButton />
    </>
  );
};

const ContactRoute = () => {
  const { isSubdomain, isLoading } = useTenant();
  if (isLoading) return <PageLoader />;
  if (isSubdomain) return <LazyWrapper><TenantContactPage /></LazyWrapper>;
  return (
    <>
      <Navbar />
      <LazyWrapper><PlatformContact /></LazyWrapper>
      <Footer />
      <WhatsAppButton />
    </>
  );
};

const SchoolActivitiesRoute = () => {
  const { isSubdomain, isLoading } = useTenant();
  if (isLoading) return <PageLoader />;
  if (isSubdomain) return <LazyWrapper><TenantSchoolActivitiesPage /></LazyWrapper>;
  return (
    <>
      <Navbar />
      <LazyWrapper><School_Activities /></LazyWrapper>
      <Footer />
      <WhatsAppButton />
    </>
  );
};

// Teacher protected layout
const TeacherLayout = () => (
  <ProtectedRoute allowedRoles={[UserRole.TEACHER]}>
    <Outlet />
  </ProtectedRoute>
);

// Admin protected layout
const AdminProtectedLayout = () => (
  <ProtectedRoute allowedRoles={[
    UserRole.ADMIN,
    UserRole.SUPERADMIN,
    UserRole.SECONDARY_ADMIN,
    UserRole.SENIOR_SECONDARY_ADMIN,
    UserRole.JUNIOR_SECONDARY_ADMIN,
    UserRole.PRIMARY_ADMIN,
    UserRole.NURSERY_ADMIN
  ]}>
    <LazyWrapper>
       <PromotionThresholdProvider>
        <AdminLayout />
      </PromotionThresholdProvider>
    </LazyWrapper>
  </ProtectedRoute>
);

// Route decision component based on tenant context
const TenantAwareRedirect = () => {
  const { isSubdomain, isLoading, error, tenant } = useTenant();

  if (isLoading) {
    return <PageLoader />;
  }

  // If on subdomain but tenant not found, show error
  if (isSubdomain && error) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-gray-50 dark:bg-gray-950 px-4">
        <div className="max-w-md w-full bg-white dark:bg-gray-900 rounded-xl p-8 border border-gray-200 dark:border-gray-800 text-center">
          <h1 className="text-xl font-semibold text-gray-900 dark:text-white mb-2">School Not Found</h1>
          <p className="text-sm text-gray-500 dark:text-gray-400 mb-6">
            The school you're looking for doesn't exist or has been deactivated.
          </p>
          <a
            href="https://nuventacloud.com"
            className="inline-block bg-blue-600 hover:bg-blue-700 text-white py-2.5 px-6 rounded-lg text-sm font-medium transition-colors"
          >
            Go to Main Site
          </a>
        </div>
      </div>
    );
  }

  // If on subdomain, show subdomain content (login by default)
  if (isSubdomain && tenant) {
    return <Navigate to="/login" replace />;
  }

  // If on main domain, show main domain content
  return <Outlet />;
};

// Create the router configuration
export const router = createBrowserRouter([
  {
    path: '/',
    element: <RootLayout />,
    errorElement: <RouteErrorElement />,
    children: [
      // ========================================
      // ROOT - Tenant-aware redirect (shows home on main domain, redirects to login on subdomain)
      // ========================================
      {
        index: true,
        element: <HomeOrRedirect />,
      },

      // ========================================
      // MAIN DOMAIN ROUTES (Marketing & Registration)
      // ========================================
      {
        element: <MainDomainLayout />,
        children: [
          {
            path: 'how-to-apply',
            element: <LazyWrapper><HowToApplyPage /></LazyWrapper>,
          },
          {
            path: 'book-demo',
            element: <LazyWrapper><BookDemoPage /></LazyWrapper>,
          },
          {
            path: 'review/:token',
            element: <LazyWrapper><ReviewFormPage /></LazyWrapper>,
          },
          {
            path: 'school-login',
            element: <LazyWrapper><SchoolLoginFinderPage /></LazyWrapper>,
          },
          {
            path: 'affiliate',
            element: <LazyWrapper><AffiliateSignupPage /></LazyWrapper>,
          },
          {
            path: 'affiliate/verify',
            element: <LazyWrapper><AffiliateVerifyPage /></LazyWrapper>,
          },
        ]
      },

      // Subdomain-aware routes (tenant page on subdomain, platform page on main domain)
      {
        path: 'about',
        element: <AboutRoute />,
      },
      {
        path: 'contact',
        element: <ContactRoute />,
      },
      {
        path: 'school_activities',
        element: <SchoolActivitiesRoute />,
      },
      // Schools link event buttons to /event or /events; both show the
      // school's events.
      {
        path: 'event',
        element: <SchoolActivitiesRoute />,
      },
      {
        path: 'events',
        element: <SchoolActivitiesRoute />,
      },

      // Onboarding routes (no navbar/footer)
      {
        path: 'onboarding',
        children: [
          {
            path: 'register',
            element: <LazyWrapper><SchoolRegistrationPage /></LazyWrapper>,
          },
          {
            path: 'services',
            element: <LazyWrapper><ServiceSelectionPage /></LazyWrapper>,
          },
          {
            path: 'complete',
            element: <LazyWrapper><RegistrationCompletePage /></LazyWrapper>,
          }
        ]
      },


      

      // ========================================
      // SUBDOMAIN ROUTES (School Portal)
      // ========================================

      // Setup route (Subdomain - for token exchange after registration)
      {
        path: 'setup',
        element: <LazyWrapper><SetupPage /></LazyWrapper>,
      },

      // Tenant-only public sub-pages
      {
        path: 'admissions',
        element: <LazyWrapper><TenantAdmissionsPage /></LazyWrapper>,
      },
      // Auth routes (Subdomain - standalone pages)
      {
        path: 'login',
        element: <LazyWrapper><SubdomainLandingPage /></LazyWrapper>,
      },
      {
        path: 'supabase-login',
        element: <LazyWrapper><AdminLoginPage /></LazyWrapper>,
      },
      {
        path: 'verify-email',
        element: <LazyWrapper><EmailVerification /></LazyWrapper>,
      },

      // Student routes
      {
        path: 'student',
        children: [
          {
            path: 'dashboard',
            element: (
              <ProtectedRoute allowedRoles={[UserRole.STUDENT]}>
                <LazyWrapper><StudentDashboard /></LazyWrapper>
              </ProtectedRoute>
            ),
          },
          {
            path: 'cbt/:paperId',
            element: (
              <ProtectedRoute allowedRoles={[UserRole.STUDENT]}
                loginPath={StationService.isStationBrowser() ? '/station' : '/login'}>
                <LazyWrapper><StudentCBTExamPage /></LazyWrapper>
              </ProtectedRoute>
            ),
          },
        ]
      },

      // Exam station: CBT on a school's own network (see docs/cbt-offline-station.md)
      {
        path: 'station',
        children: [
          { index: true, element: <LazyWrapper><StationPage /></LazyWrapper> },
          { path: 'staff', element: <LazyWrapper><StationStaffPage /></LazyWrapper> },
          {
            path: 'board/:paperId',
            element: (
              <ProtectedRoute allowedRoles={[UserRole.ADMIN]} loginPath="/station/staff">
                <LazyWrapper><StationBoardPage /></LazyWrapper>
              </ProtectedRoute>
            ),
          },
        ],
      },

      // Parent routes
      {
        path: 'parent',
        children: [
          {
            path: 'dashboard',
            element: (
              <ProtectedRoute allowedRoles={[UserRole.PARENT]}>
                <LazyWrapper><ParentDashboard /></LazyWrapper>
              </ProtectedRoute>
            ),
          }
        ]
      },

      // Teacher routes
      {
        path: 'teacher',
        element: <TeacherLayout />,
        children: [
          {
            path: 'dashboard',
            element: <TeacherDashboardRoute />,
          },
          {
            path: 'activity-log',
            element: <LazyWrapper><StaffActivityLogPage /></LazyWrapper>,
          },
          {
            path: 'profile',
            element: <LazyWrapper><TeacherProfile /></LazyWrapper>,
          },
          {
            path: 'bio/:teacherId',
            element: <LazyWrapper><TeacherBio /></LazyWrapper>,
          },
          {
            path: 'classes',
            element: <LazyWrapper><TeacherClasses /></LazyWrapper>,
          },
          {
            path: 'attendance/:classId?',
            element: <LazyWrapper><TeacherAttendance /></LazyWrapper>,
          },
          {
            path: 'attendance',
            element: <LazyWrapper><TeacherAttendance /></LazyWrapper>,
          },
          {
            path: 'students/:classId',
            element: <LazyWrapper><TeacherStudents /></LazyWrapper>,
          },
          {
            path: 'student/:studentId',
            element: <LazyWrapper><TeacherStudentProfile /></LazyWrapper>,
          },
          {
            path: 'students',
            element: <LazyWrapper><TeacherStudentsList /></LazyWrapper>,
          },
          {
            path: 'exams',
            element: <LazyWrapper><TeacherExams /></LazyWrapper>,
          },
          {
            path: 'invigilate',
            element: <LazyWrapper><TeacherInvigilationPage /></LazyWrapper>,
          },
          {
            path: 'invigilate/:paperId',
            element: <LazyWrapper><TeacherInvigilationPage /></LazyWrapper>,
          },
          {
            path: 'question-bank',
            element: <LazyWrapper><QuestionBankManager /></LazyWrapper>,
          },
          {
            path: 'exam-templates',
            element: <LazyWrapper><ExamTemplateManager /></LazyWrapper>,
          },
          {
            path: 'exam-reviews',
            element: <LazyWrapper><ExamReviewManager /></LazyWrapper>,
          },
          {
            path: 'results',
            element: <LazyWrapper><TeacherResults /></LazyWrapper>,
          },
          {
            path: 'schedule',
            element: <LazyWrapper><TeacherSchedule /></LazyWrapper>,
          },
          {
            path: 'assignments',
            element: <LazyWrapper><TeacherAssignments /></LazyWrapper>,
          },
          {
            path: 'messages',
            element: <LazyWrapper><TeacherMessages /></LazyWrapper>,
          },
          {
            path: 'subjects',
            element: <LazyWrapper><TeacherSubjects /></LazyWrapper>,
          },
          {
            path: 'subjects/:subjectId',
            element: <LazyWrapper><TeacherSubjectDetail /></LazyWrapper>,
          }
        ]
      },

      // Admin routes
      {
        path: 'admin',
        element: <AdminProtectedLayout />,
        children: [

          {
            path: 'classroom-management',
            element: (
              <LazyWrapper>
                <ClassroomProvider>
                  <Outlet />
                </ClassroomProvider>
              </LazyWrapper>
            ),
            children: [
              {
                path: 'classes',
                element: <LazyWrapper><AdminClassroomManagement /></LazyWrapper>,
              },
              {
                path: 'classrooms/:classroomId',
                element: <LazyWrapper><ClassroomDetailPage /></LazyWrapper>,
              },
              {
                path: 'subjects',
                element: <LazyWrapper><AdminSubjectManagement /></LazyWrapper>,
              },
              {
                path: 'settings',
                element: <LazyWrapper><SettingsPage /></LazyWrapper>,
              },
            ],
            
          },

          {
            index: true,
            element: <LazyWrapper><AdminDashboardContentLoader /></LazyWrapper>,
          },
          {
            path: 'dashboard',
            element: <LazyWrapper><AdminDashboardContentLoader /></LazyWrapper>,
          },
          {
            path: 'student_bulk_upload',
            element: <LazyWrapper><BulkUploadPage/></LazyWrapper>
          },
          {
            path: 'token-generator',
            element: <LazyWrapper><AdminTokenGenerator /></LazyWrapper>,
          },
          
          {
            path: 'admin-remarks',
            element: <LazyWrapper><AdminRemarksAndSignatureManager /></LazyWrapper>,
          },
          {
            path: 'students',
            element: <LazyWrapper><StudentList /></LazyWrapper>,
          },
          {
            path: 'student_promotions',
            element: <LazyWrapper><PromotionDashboard /></LazyWrapper>,
          },
          {
            path: 'students/:id',
            element: <LazyWrapper><StudentDetailView /></LazyWrapper>,
          },
          {
            path: 'students/add',
            element: <LazyWrapper><AddStudentForm /></LazyWrapper>,
          },
          {
            path: 'students/:id/edit',
            element: <LazyWrapper><EditStudentForm /></LazyWrapper>,
          },
          {
            path: 'results',
            element: <LazyWrapper><AdminResultManagement /></LazyWrapper>,
          },
          {
            path: 'results/student/:studentId',
            element: <LazyWrapper><StudentResultDetail /></LazyWrapper>,
          },
          
          {
            path: 'exams',
            element: <LazyWrapper><AdminExamsManagement /></LazyWrapper>,
          },
          {
            path: 'exam-schedules',
            element: <LazyWrapper><AdminExamScheduleManagement /></LazyWrapper>,
          },
          {
            path: 'cbt-invigilation',
            element: <LazyWrapper><AdminInvigilationPage /></LazyWrapper>,
          },
          {
            path: 'cbt-invigilation/:paperId',
            element: <LazyWrapper><AdminInvigilationPage /></LazyWrapper>,
          },
          {
            path: 'lessons',
            element: <LazyWrapper><AdminLessonsManagement /></LazyWrapper>,
          },
          {
            path: 'attendance',
            element: <LazyWrapper><AdminAtendanceMangement /></LazyWrapper>,
          },
          {
            path: 'gate-tracker',
            element: <LazyWrapper><AdminGateTrackerManagement /></LazyWrapper>,
          },
          
          {
            path: 'lesson_attendance',
            element: <LazyWrapper><AdminLessonAttendanceViewManagement /></LazyWrapper>,
          },

          {
            path: 'teachers',
            element: <LazyWrapper><AllTeachers /></LazyWrapper>,
          },
          {
            path: 'staff-activities',
            element: <LazyWrapper><StaffActivitiesPage /></LazyWrapper>,
          },
          {
            path: 'appraisals',
            element: <LazyWrapper><PerformanceAppraisalPage /></LazyWrapper>,
          },
          {
            path: 'staff-notes',
            element: <LazyWrapper><StaffNotesPage /></LazyWrapper>,
          },
          {
            path: 'pd-review',
            element: <LazyWrapper><ProfessionalDevelopmentAdminPage /></LazyWrapper>,
          },
          {
            path: 'teacher_bulk_upload',
            element: <LazyWrapper><TeacherBulkUploadPage /></LazyWrapper>,
          },
          {
            path: 'teachers/add',
            element: <LazyWrapper><AddTeacherForm /></LazyWrapper>,
          },
          {
            path: 'parents',
            element: <LazyWrapper><AllParents /></LazyWrapper>,
          },
          {
            path: 'parents/add',
            element: <LazyWrapper><AddParentForm /></LazyWrapper>,
          },
          {
            path: 'parent_bulk_upload',
            element: <LazyWrapper><ParentBulkUploadPage/></LazyWrapper>
          },
          {
            path: 'admins',
            element: <LazyWrapper><AllAdmins /></LazyWrapper>,
          },
          {
            path: 'admins/add',
            element: <LazyWrapper><AddAdminForm /></LazyWrapper>,
          },
          {
            path: 'settings',
            element: <LazyWrapper><SettingsPage /></LazyWrapper>,
          },
          {
            path: 'messages',
            element: <LazyWrapper><MessageManagement /></LazyWrapper>,
          },
          {
            path: 'password-recovery',
            element: <LazyWrapper><PasswordRecovery /></LazyWrapper>,
          },
          // {
          //   path: 'result-checker',
          //   element: <LazyWrapper><ResultChecker /></LazyWrapper>,
          // },
          // {
          //   path: 'student-result-checker',
          //   element: <LazyWrapper><StudentResultChecker onClose={() => {}} /></LazyWrapper>,
          // },
          // Fees parents paid in cash or by transfer
          {
            path: 'fee-payments',
            element: <LazyWrapper><FeePayments /></LazyWrapper>,
          },
          // Billing routes
          {
            path: 'billing',
            element: <LazyWrapper><BillingDashboard /></LazyWrapper>,
          },
          {
            path: 'billing/generate-invoice',
            element: <LazyWrapper><GenerateInvoice /></LazyWrapper>,
          },
          {
            path: 'billing/invoices/:invoiceId',
            element: <LazyWrapper><InvoiceDetail /></LazyWrapper>,
          },
          {
            // Paystack returns the payer here after hosted checkout.
            // Kept inside the protected admin tree: the session survives the
            // round trip, and verification should only run for a signed-in user.
            path: 'billing/payment-callback',
            element: <LazyWrapper><PaymentCallback /></LazyWrapper>,
          }
        ]
      },

      // Platform Admin routes (accessed from main domain or platform subdomain)
      {
        path: 'platform-admin',
        children: [
          {
            path: 'login',
            element: <LazyWrapper><PlatformAdminLoginPage /></LazyWrapper>,
          },
          {
            path: 'pending-payments',
            element: (
              <ProtectedRoute allowedRoles={[UserRole.PLATFORM_ADMIN, UserRole.SUPERADMIN]}>
                <LazyWrapper><PendingPayments /></LazyWrapper>
              </ProtectedRoute>
            ),
          }
        ]
      },

      // Super Admin (Platform level - protected, redirect to platform-admin/login if not authorised)
      {
        path: 'super-admin/dashboard',
        element: (
          <ProtectedRoute
            allowedRoles={[UserRole.SUPERADMIN, UserRole.PLATFORM_ADMIN, UserRole.MARKETER]}
            loginPath="/platform-admin/login"
          >
            <LazyWrapper><SuperAdminPage /></LazyWrapper>
          </ProtectedRoute>
        ),
      },

      // 404
      {
        path: '*',
        element: <LazyWrapper><NotFound /></LazyWrapper>,
      }
    ]
  }
]);

export default router;
