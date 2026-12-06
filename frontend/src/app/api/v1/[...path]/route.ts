import { isIP } from 'node:net';
import { NextRequest, NextResponse } from 'next/server';

export const dynamic = 'force-dynamic';
const accessCookie = 'cortex_access';
const refreshCookie = 'cortex_refresh';

function isForwardableIp(address: string): boolean {
  return !address.includes('%') && isIP(address) !== 0;
}

function clearSession(response: NextResponse) {
  response.cookies.delete(accessCookie);
  response.cookies.delete(refreshCookie);
  return response;
}

async function proxy(request: NextRequest, { params }: { params: { path: string[] } }) {
  const method = request.method;
  const mutation = !['GET', 'HEAD', 'OPTIONS'].includes(method);
  const origin = request.headers.get('origin');
  if (mutation && origin) {
    let sameOrigin = false;
    try {
      sameOrigin = new URL(origin).host === (request.headers.get('host') ?? request.nextUrl.host);
    } catch {
      // Reject missing or malformed origins supplied by a browser.
    }
    if (!sameOrigin) return NextResponse.json({ detail: 'Invalid request origin' }, { status: 403 });
  }

  const path = params.path.map(encodeURIComponent).join('/');
  const headers = new Headers();
  for (const name of ['accept', 'content-type', 'authorization']) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  // Enable only on a private listener reached through an ingress that
  // strips browser-supplied IP headers and sets this from its socket peer.
  if (process.env.CORTEX_TRUST_INGRESS_HEADERS === 'true') {
    const peer = request.headers.get('x-cortex-ingress-peer')?.trim();
    if (peer && isForwardableIp(peer)) {
      const chain = request.headers.get('x-forwarded-for')?.split(',').map(value => value.trim()) ?? [];
      const verifiedChain = chain.every(isForwardableIp) ? chain : [];
      headers.set('x-forwarded-for', [...verifiedChain, peer].join(', '));
    }
  }
  const access = request.cookies.get(accessCookie)?.value;
  if (!headers.has('authorization') && access) headers.set('authorization', `Bearer ${access}`);

  let body: ArrayBuffer | string | undefined;
  if (mutation) body = await request.arrayBuffer();
  if (method === 'POST' && ['auth/refresh', 'auth/logout'].includes(path)) {
    headers.set('content-type', 'application/json');
    body = JSON.stringify({ refresh_token: request.cookies.get(refreshCookie)?.value ?? '' });
  }

  const upstreamOrigin = process.env.CORTEX_API_ORIGIN ?? 'http://localhost:8000';
  let upstream: Response;
  try {
    upstream = await fetch(new URL(`/api/v1/${path}${request.nextUrl.search}`, upstreamOrigin), {
      method,
      headers,
      body,
      cache: 'no-store',
      redirect: 'manual',
      signal: request.signal,
    });
  } catch {
    return NextResponse.json({ detail: 'Cortex API is unavailable' }, { status: 502 });
  }

  if (method === 'POST' && upstream.ok && ['auth/login', 'auth/refresh'].includes(path)) {
    const { access_token, refresh_token } = await upstream.json();
    const result = new NextResponse(null, { status: 204 });
    const attributes = {
      httpOnly: true,
      sameSite: 'lax' as const,
      secure: request.nextUrl.protocol === 'https:' || request.headers.get('x-forwarded-proto') === 'https',
      path: '/',
    };
    result.cookies.set(accessCookie, access_token, attributes);
    result.cookies.set(refreshCookie, refresh_token, { ...attributes, maxAge: 7 * 24 * 60 * 60 });
    return result;
  }

  const responseHeaders = new Headers({ 'Cache-Control': 'no-store' });
  for (const name of ['content-type', 'retry-after', 'www-authenticate', 'x-request-id']) {
    const value = upstream.headers.get(name);
    if (value) responseHeaders.set(name, value);
  }
  const result = new NextResponse(upstream.body, { status: upstream.status, headers: responseHeaders });
  if ((method === 'DELETE' && path === 'auth/me' && upstream.ok) ||
      (method === 'POST' && ['auth/logout', 'auth/change-password/confirm'].includes(path) && upstream.ok) ||
      (path === 'auth/refresh' && [400, 401, 403, 422].includes(upstream.status))) {
    return clearSession(result);
  }
  return result;
}

export { proxy as GET, proxy as HEAD, proxy as POST, proxy as PUT, proxy as PATCH, proxy as DELETE };
