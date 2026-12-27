import { useEffect, useRef, useState } from "react";
import type { Overview } from "@/lib/api";

export interface LivePayload {
  overview: Overview;
  simulator: {
    running: boolean;
    paused: boolean;
    sent: number;
    created: number;
    duplicates_blocked: number;
    rejected: number;
    elapsed_seconds: number;
  };
  recent_events: Array<{
    id: string;
    idempotency_key: string;
    status: string;
    amount_minor: number;
    payer_account: string;
    payee_account: string;
  }>;
}

export type ConnectionState = "live" | "reconnecting";

export function useLiveStream() {
  const [data, setData] = useState<LivePayload | null>(null);
  const [status, setStatus] = useState<ConnectionState>("reconnecting");
  const retryDelay = useRef(1000);
  const timerRef = useRef<number | null>(null);
  const pollRef = useRef<number | null>(null);

  useEffect(() => {
    let es: EventSource | null = null;
    let cancelled = false;

    const stopPolling = () => {
      if (pollRef.current !== null) {
        window.clearInterval(pollRef.current);
        pollRef.current = null;
      }
    };

    const startPollingFallback = () => {
      if (pollRef.current !== null || cancelled) return;
      const pollOnce = async () => {
        try {
          const res = await fetch("/v1/stats/overview");
          if (!res.ok || cancelled) return;
          const overview = (await res.json()) as Overview;
          setData((prev) => ({
            overview,
            simulator: prev?.simulator ?? {
              running: false,
              paused: false,
              sent: 0,
              created: 0,
              duplicates_blocked: 0,
              rejected: 0,
              elapsed_seconds: 0,
            },
            recent_events: prev?.recent_events ?? [],
          }));
        } catch {
          // stay in reconnecting state
        }
      };
      void pollOnce();
      pollRef.current = window.setInterval(() => {
        void pollOnce();
      }, 5000);
    };

    const scheduleReconnect = () => {
      if (timerRef.current !== null) window.clearTimeout(timerRef.current);
      const delay = retryDelay.current;
      retryDelay.current = Math.min(delay * 2, 15000);
      timerRef.current = window.setTimeout(connect, delay);
    };

    const connect = () => {
      if (cancelled || typeof EventSource === "undefined") {
        startPollingFallback();
        return;
      }
      try {
        es = new EventSource("/v1/stream");
      } catch {
        setStatus("reconnecting");
        startPollingFallback();
        scheduleReconnect();
        return;
      }

      es.onopen = () => {
        if (cancelled) return;
        retryDelay.current = 1000;
        stopPolling();
        setStatus("live");
      };

      es.addEventListener("update", (ev: MessageEvent<string>) => {
        if (cancelled) return;
        try {
          const parsed = JSON.parse(ev.data) as LivePayload;
          stopPolling();
          setData(parsed);
          setStatus("live");
        } catch {
          // ignore malformed SSE chunk
        }
      });

      es.onerror = () => {
        if (cancelled) return;
        setStatus("reconnecting");
        es?.close();
        startPollingFallback();
        scheduleReconnect();
      };
    };

    connect();

    return () => {
      cancelled = true;
      es?.close();
      stopPolling();
      if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    };
  }, []);

  return { data, status };
}
