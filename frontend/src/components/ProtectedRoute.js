import { Navigate, Outlet } from 'react-router-dom';
import { getAuth } from '@/utils/auth';

// Wraps routes that need a login. With `role`, only that role may enter.
export default function ProtectedRoute({ role }) {
  const { token, user } = getAuth();
  if (!token || !user) return <Navigate to={`/login?tab=${role || 'student'}`} replace />;
  if (role && user.role !== role) return <Navigate to={`/${user.role}/dashboard`} replace />;
  return <Outlet />;
}
