// =============================================================================
// Chat API — SSE streaming + session management
// =============================================================================

import { apiClient } from './client';
import { refreshSession } from '../auth/auth-interceptor';

export interface ChatMessage {
  role: 'user' | 'assistant';
  content: string;
  created_at: string;
}

export interface ChatSessionResponse {
  session_id: string;
  job_id: string;
}

export interface ChatHistoryResponse {
  session_id: string;
  job_id: string;
  messages: ChatMessage[];
}

/** Create a new chat session for a job */
export async function createSession(jobId: string): Promise<ChatSessionResponse> {
  const { data } = await apiClient.post<ChatSessionResponse>(
    '/chat/session',
    null,
    { params: { job_id: jobId } }
  );
  return data;
}

/** Get chat history for an existing session */
export async function getChatHistory(sessionId: string): Promise<ChatHistoryResponse> {
  const { data } = await apiClient.get<ChatHistoryResponse>(
    `/chat/session/${sessionId}/history`
  );
  return data;
}

/** Delete a chat session and all its messages. DELETE /chat/session/:id */
export async function deleteSession(sessionId: string): Promise<void> {
  await apiClient.delete(`/chat/session/${sessionId}`);
}

/** Stream a chat response via SSE. Returns an AbortController for cancellation. */
export function streamChat(
  jobId: string,
  message: string,
  sessionId: string | null,
  callbacks: {
    onSessionId: (id: string) => void;
    onChunk: (text: string) => void;
    onDone: () => void;
    onError: (error: string) => void;
  }
): AbortController {
  const controller = new AbortController();

  const body = JSON.stringify({
    job_id: jobId,
    message,
    session_id: sessionId,
  });

  const connect = () => fetch('/api/v1/chat/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body,
    signal: controller.signal,
  });

  connect()
    .then(async response => {
      if (response.status !== 401) return response;
      await refreshSession();
      return connect();
    })
    .then(async (response) => {
      if (!response.ok) {
        const err = await response.text();
        callbacks.onError(`Server error: ${response.status} — ${err}`);
        return;
      }

      const reader = response.body?.getReader();
      if (!reader) {
        callbacks.onError('No response stream available');
        return;
      }

      const decoder = new TextDecoder();
      let buffer = '';

      function dispatch(line: string): boolean {
        if (!line.startsWith('data:')) return false;
        let event;
        try {
          event = JSON.parse(line.slice(5).trim());
        } catch {
          return false;
        }
        switch (event?.type) {
          case 'session':
            callbacks.onSessionId(event.session_id);
            break;
          case 'chunk':
            callbacks.onChunk(event.text);
            break;
          case 'done':
            callbacks.onDone();
            return true;
          case 'error':
            callbacks.onError(event.message);
            return true;
        }
        return false;
      }

      try {
        while (!controller.signal.aborted) {
          const { done, value } = await reader.read();
          if (controller.signal.aborted) return;
          buffer += done ? decoder.decode() : decoder.decode(value, { stream: true });
          const lines = buffer.split('\n');
          buffer = lines.pop() ?? '';
          if (lines.some(dispatch)) return;
          if (done) {
            if (!dispatch(buffer)) callbacks.onError('The chat stream ended before it completed.');
            return;
          }
        }
      } finally {
        void reader.cancel().catch(() => {});
        reader.releaseLock();
      }
    })
    .catch((err) => {
      if (err.name !== 'AbortError') {
        callbacks.onError(err.message ?? 'Connection failed');
      }
    });

  return controller;
}
