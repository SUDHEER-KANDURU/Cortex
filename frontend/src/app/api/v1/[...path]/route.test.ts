// @vitest-environment node
import { NextRequest } from 'next/server';
import { afterEach, expect, it, vi } from 'vitest';
import { GET, POST } from './route';

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

it('appends the verified ingress peer to a forwarded chain', async () => {
  vi.stubEnv('CORTEX_TRUST_INGRESS_HEADERS', 'true');
  const fetcher = vi.fn().mockResolvedValue(Response.json({}));
  vi.stubGlobal('fetch', fetcher);
  await GET(new NextRequest('http://localhost/api/v1/health', {
    headers: {
      'x-forwarded-for': '198.51.100.2, 172.28.0.3',
      'x-cortex-ingress-peer': '198.51.100.8',
    },
  }), { params: { path: ['health'] } });
  const headers = fetcher.mock.calls[0][1].headers;
  expect(headers.get('x-forwarded-for')).toBe('198.51.100.2, 172.28.0.3, 198.51.100.8');
  expect(headers.get('x-cortex-ingress-peer')).toBeNull();
});

it.each([
  ['false', '198.51.100.8'],
  ['true', 'invalid-address'],
])('ignores incoming client IP headers without a verified ingress peer', async (trust, peer) => {
  vi.stubEnv('CORTEX_TRUST_INGRESS_HEADERS', trust);
  const fetcher = vi.fn().mockResolvedValue(Response.json({}));
  vi.stubGlobal('fetch', fetcher);
  await GET(new NextRequest('http://localhost/api/v1/health', {
    headers: { 'x-forwarded-for': '198.51.100.2', 'x-cortex-ingress-peer': peer },
  }), { params: { path: ['health'] } });
  expect(fetcher.mock.calls[0][1].headers.get('x-forwarded-for')).toBeNull();
});

it('uses the runtime API origin and keeps browser tokens in HttpOnly cookies', async () => {
  vi.stubEnv('CORTEX_API_ORIGIN', 'http://cortex-api:8000');
  const fetcher = vi.fn().mockResolvedValue(Response.json({
    access_token: 'browser-access', refresh_token: 'browser-refresh',
  }));
  vi.stubGlobal('fetch', fetcher);
  const response = await POST(
    new NextRequest('https://cortex.example/api/v1/auth/login', {
      method: 'POST', body: '{}', headers: { origin: 'https://cortex.example' },
    }),
    { params: { path: ['auth', 'login'] } },
  );
  expect(String(fetcher.mock.calls[0][0])).toBe('http://cortex-api:8000/api/v1/auth/login');
  const cookies = response.headers.get('set-cookie');
  expect(cookies).toContain('HttpOnly');
  expect(cookies).toContain('Secure');
  expect(cookies).toContain('cortex_refresh=browser-refresh');
  expect(await response.text()).toBe('');
});

it('forwards the access cookie as authorization and rejects cross-origin writes', async () => {
  const fetcher = vi.fn().mockResolvedValue(Response.json({ id: 'owner' }));
  vi.stubGlobal('fetch', fetcher);
  const scope = { params: { path: ['auth', 'me'] } };
  const response = await GET(new NextRequest('https://cortex.example/api/v1/auth/me', {
    headers: { cookie: 'cortex_access=browser-access' },
  }), scope);
  expect(await response.json()).toEqual({ id: 'owner' });
  expect(fetcher.mock.calls[0][1].headers.get('authorization')).toBe('Bearer browser-access');
  const denied = await POST(new NextRequest('https://cortex.example/api/v1/auth/me', {
    method: 'POST', headers: { origin: 'https://other.example' },
  }), scope);
  expect(denied.status).toBe(403);
  expect(fetcher).toHaveBeenCalledTimes(1);
});


it('revokes the browser session upstream before clearing both cookies', async () => {
  const fetcher = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
  vi.stubGlobal('fetch', fetcher);
  const response = await POST(new NextRequest('https://cortex.example/api/v1/auth/logout', {
    method: 'POST',
    headers: { cookie: 'cortex_access=browser-access; cortex_refresh=browser-refresh' },
  }), { params: { path: ['auth', 'logout'] } });
  expect(fetcher).toHaveBeenCalledTimes(1);
  expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual({ refresh_token: 'browser-refresh' });
  expect(response.status).toBe(204);
  expect(response.headers.get('set-cookie')).toContain('cortex_access=;');
  expect(response.headers.get('set-cookie')).toContain('cortex_refresh=;');
});
