import { Navigate, useLocation } from 'react-router-dom';
import { useAuth } from '@/hooks/useAuth';
import SchoolLoader from '@/components/common/SchoolLoader';
import { UserRole } from '@/types/types';

interface ProtectedRouteProps {
  children: React.ReactNode;
  allowedRoles: UserRole[];
  /** Override the login redirect. Defaults to '/login'. */
  loginPath?: string;
}

const ProtectedRoute = ({ children, allowedRoles, loginPath = '/login' }: ProtectedRouteProps) => {
  const { user, isAuthenticated, isLoading } = useAuth();
  const location = useLocation();

  // Show loading state while checking authentication
  if (isLoading) return <SchoolLoader label="Verifying access…" />;

  // If not authenticated, redirect to login page
  if (!isAuthenticated || !user) {
    return <Navigate to={loginPath} state={{ from: location }} replace />;
  }

  // Check if user's role is allowed
  if (!allowedRoles.includes(user.role)) {
    // Redirect to appropriate dashboard based on their actual role
    switch (user.role) {
      case UserRole.ADMIN:
        return <Navigate to="/admin/dashboard" replace />;
      case UserRole.TEACHER:
        return <Navigate to="/teacher/dashboard" replace />;
      case UserRole.STUDENT:
        return <Navigate to="/student/dashboard" replace />;
      case UserRole.PARENT:
        return <Navigate to="/parent/dashboard" replace />;
      default:
        return <Navigate to="/" replace />;
    }
  }

  // User is authenticated and has the correct role
  return <>{children}</>;
};

export default ProtectedRoute;
