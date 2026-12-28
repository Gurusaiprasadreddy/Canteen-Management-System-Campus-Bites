const load = (env) => {
  jest.resetModules();
  delete process.env.REACT_APP_BACKEND_URL;
  delete process.env.REACT_APP_API_URL;
  Object.assign(process.env, env);
  return require('./config');
};

test('both backend variables work, with or without /api', () => {
  expect(load({}).BACKEND_URL).toBe('http://localhost:8001');
  expect(load({ REACT_APP_BACKEND_URL: 'https://api.test/' }).BACKEND_URL).toBe('https://api.test');
  expect(load({ REACT_APP_API_URL: 'https://api.test/api' }).BACKEND_URL).toBe('https://api.test');
});

test('image URLs follow the configured backend', () => {
  const { getImageUrl } = load({ REACT_APP_BACKEND_URL: 'https://api.test' });
  expect(getImageUrl('/static/a b.jpg')).toBe('https://api.test/static/a%20b.jpg');
  expect(getImageUrl('http://localhost:8001/static/a.jpg')).toBe('https://api.test/static/a.jpg');
  expect(getImageUrl('https://cdn.test/a.jpg')).toBe('https://cdn.test/a.jpg');
  expect(getImageUrl('')).toBeNull();
});
