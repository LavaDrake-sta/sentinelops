/**
 * Subscribes to /api/v1/live and invalidates exactly the queries an event affects.
 * Events say *what* changed; the data itself is re-fetched through the REST API, so a
 * missed event is harmless. Reconnects with backoff when the connection drops.
 */

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { keys } from "../api/queries";

export type LiveState = "connecting" | "live" | "offline";

interface LiveEvent {
  type: "server.metrics" | "server.logs" | "fleet.changed" | "alerts.changed" | "server.security" | "server.recovery" | "ping";
  server_id?: string;
}

export function liveUrl(location: Pick<Location, "protocol" | "host"> = window.location): string {
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${location.host}/api/v1/live`;
}

export function useLiveUpdates(): LiveState {
  const queryClient = useQueryClient();
  const [state, setState] = useState<LiveState>("connecting");

  useEffect(() => {
    if (typeof WebSocket === "undefined") return;
    let socket: WebSocket | null = null;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let attempt = 0;
    let closed = false;

    const connect = () => {
      socket = new WebSocket(liveUrl());
      socket.onopen = () => {
        attempt = 0;
        setState("live");
      };
      socket.onmessage = (message: MessageEvent<string>) => {
        let event: LiveEvent;
        try {
          event = JSON.parse(message.data) as LiveEvent;
        } catch {
          return;
        }
        if (event.type === "fleet.changed") {
          void queryClient.invalidateQueries({ queryKey: keys.fleet });
          void queryClient.invalidateQueries({ queryKey: ["server"] });
        } else if (event.type === "server.metrics" && event.server_id) {
          void queryClient.invalidateQueries({ queryKey: keys.fleetVitals });
          void queryClient.invalidateQueries({ queryKey: keys.serverLatest(event.server_id) });
          void queryClient.invalidateQueries({ queryKey: ["server", event.server_id, "series"] });
          void queryClient.invalidateQueries({ queryKey: keys.server(event.server_id), exact: true });
        } else if (event.type === "server.logs" && event.server_id) {
          void queryClient.invalidateQueries({ queryKey: ["server", event.server_id, "logs"] });
        } else if (event.type === "server.recovery" && event.server_id) {
          void queryClient.invalidateQueries({ queryKey: keys.recovery(event.server_id) });
        } else if (event.type === "server.security") {
          void queryClient.invalidateQueries({ queryKey: keys.security });
        } else if (event.type === "alerts.changed") {
          void queryClient.invalidateQueries({ queryKey: keys.alerts });
          void queryClient.invalidateQueries({ queryKey: keys.fleetSummary });
        }
      };
      socket.onclose = () => {
        if (closed) return;
        setState("offline");
        attempt += 1;
        retry = setTimeout(connect, Math.min(30_000, 1_000 * 2 ** attempt));
      };
    };

    connect();
    return () => {
      closed = true;
      clearTimeout(retry);
      socket?.close();
    };
  }, [queryClient]);

  return state;
}
