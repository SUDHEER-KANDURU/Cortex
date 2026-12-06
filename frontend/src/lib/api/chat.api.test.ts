// @vitest-environment node
import { afterEach, expect, it, vi } from 'vitest';
import { streamChat } from './chat.api';

afterEach(() => { vi.unstubAllGlobals(); });

it.each([
  ['data: {"type":"chunk","text":"partial"}\n\n', 'error'],
  ['data: {"type":"done"}', 'done'],
  ['data: {"type":"error","message":"server error"}', 'error'],
])('settles a closed stream once', async (body, expected) => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(body)));
  const done = vi.fn();
  const error = vi.fn();
  await new Promise<void>(resolve => {
    streamChat('job-1', 'Hello', null, {
      onSessionId: vi.fn(),
      onChunk: vi.fn(),
      onDone: () => { done(); resolve(); },
      onError: message => { error(message); resolve(); },
    });
  });
  expect(done).toHaveBeenCalledTimes(expected === 'done' ? 1 : 0);
  expect(error).toHaveBeenCalledTimes(expected === 'error' ? 1 : 0);
});
