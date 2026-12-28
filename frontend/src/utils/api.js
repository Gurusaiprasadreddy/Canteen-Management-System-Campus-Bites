import axios from 'axios';
import { BACKEND_URL } from './config';

const api = axios.create({
  baseURL: `${BACKEND_URL}/api`,
  withCredentials: true,
  headers: {
    'Content-Type': 'application/json',
  },
});

// Add token to requests if available
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// Handle response errors
api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      // Don't redirect for login/signup endpoints or if already on login page
      const isAuthRequest = error.config.url.includes('/auth/');
      const isLoginPage = window.location.pathname.includes('/login');

      if (!isAuthRequest && !isLoginPage) {
        localStorage.removeItem('token');
        localStorage.removeItem('user');
        window.location.href = '/';
      }
    }
    return Promise.reject(error);
  }
);

// Readable message from a failed request (validation errors arrive as a list)
export const getErrorMessage = (error, fallback) => {
  const detail = error.response?.data?.detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => `${d.loc?.[d.loc.length - 1]}: ${d.msg}`).join(', ');
  }
  return detail || fallback || error.message;
};

export default api;
