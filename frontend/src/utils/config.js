// Backend address. Set REACT_APP_BACKEND_URL in Vercel (no trailing /api).
const configured = process.env.REACT_APP_BACKEND_URL || process.env.REACT_APP_API_URL || 'http://localhost:8001';

export const BACKEND_URL = configured.replace(/\/+$/, '').replace(/\/api$/, '');

// Turns a stored image path into a URL. Older records contain a hard-coded localhost address.
export const getImageUrl = (url) => {
  if (!url) return null;
  const path = url.replace(/^https?:\/\/localhost:8001/, '');
  if (path.startsWith('http')) return path;
  return encodeURI(`${BACKEND_URL}${path.startsWith('/') ? '' : '/'}${path}`);
};
