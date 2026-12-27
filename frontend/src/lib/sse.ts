import { API_BASE_URL } from "./api";

export interface SSEEventMessage {
  id: string | null;
  event: string;
  data: Record<string, unknown>;
}

export interface SubscribeTaskEventsHandlers {
  onEvent: (msg: SSEEventMessage) => void;
  onStreamClosed?: (msg: SSEEventMessage) => void;
  onError?: () => void;
}

function parseEventData(raw: string): Record<string, unknown> {
  if (!raw) return {};
  try {
    const parsed: unknown = JSON.parse(raw);
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
      return parsed as Record<string, unknown>;
    }
  } catch {
    // Ignore malformed JSON payloads
  }
  return { raw };
}

export function subscribeTaskEvents(
  taskId: string,
  handlers: SubscribeTaskEventsHandlers,
): () => void {
  const url = `${API_BASE_URL}/tasks/${encodeURIComponent(taskId)}/events`;
  const source = new EventSource(url);
  let closed = false;

  const cleanup = () => {
    if (!closed) {
      closed = true;
      source.close();
    }
  };

  const handleNamed = (eventName: string) => (ev: Event) => {
    const msgEvent = ev as MessageEvent<string>;
    const parsed: SSEEventMessage = {
      id: msgEvent.lastEventId || null,
      event: eventName,
      data: parseEventData(msgEvent.data),
    };
    handlers.onEvent(parsed);
    if (eventName === "stream_closed") {
      cleanup();
      handlers.onStreamClosed?.(parsed);
    }
  };

  for (const name of ["task_started", "stage_changed", "job_imported"]) {
    source.addEventListener(name, handleNamed(name));
  }
  source.addEventListener("stream_closed", handleNamed("stream_closed"));

  source.onerror = () => {
    if (!closed) {
      cleanup();
      handlers.onError?.();
    }
  };

  return cleanup;
}
