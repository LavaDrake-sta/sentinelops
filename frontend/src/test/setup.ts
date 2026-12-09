import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";

// jsdom has neither of these; Recharts needs the first, useLiveUpdates the second.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= ResizeObserverStub as unknown as typeof ResizeObserver;

class WebSocketStub {
  onopen: (() => void) | null = null;
  onmessage: ((e: MessageEvent) => void) | null = null;
  onclose: (() => void) | null = null;
  close() {}
}
globalThis.WebSocket = WebSocketStub as unknown as typeof WebSocket;

afterEach(() => {
  cleanup();
});
