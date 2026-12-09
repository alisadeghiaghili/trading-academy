import { useEffect, useRef, useCallback, useState } from "react";

type MessageHandler = (data: any) => void;
type ConnectionStatus = "disconnected" | "connecting" | "connected";

interface UseWebSocketOptions {
  url: string;
  autoConnect?: boolean;
  /** Base delay for exponential reconnect backoff (ms). Default 1000. */
  reconnectInterval?: number;
  /** Max reconnect attempts per connection session; unlimited when omitted. */
  maxReconnects?: number;
  /**
   * Sent as an in-band `{ type: "auth", token }` message right after the
   * socket opens. Never put the token in the URL — query strings leak into
   * server/proxy logs.
   */
  authToken?: string;
  heartbeatInterval?: number;
}

const MAX_BACKOFF_MS = 30_000;

export function useWebSocket({
  url,
  autoConnect = true,
  reconnectInterval = 1000,
  maxReconnects,
  authToken,
  heartbeatInterval = 30000,
}: UseWebSocketOptions) {
  const [status, setStatus] = useState<ConnectionStatus>("disconnected");
  const [lastMessage, setLastMessage] = useState<any>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const handlersRef = useRef<Map<string, Set<MessageHandler>>>(new Map());
  const reconnectCountRef = useRef(0);
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout>>();
  const heartbeatRef = useRef<ReturnType<typeof setInterval>>();
  const mountedRef = useRef(true);
  // True when the socket was closed deliberately (disconnect/unmount) —
  // in that case no reconnect may be scheduled.
  const intentionalCloseRef = useRef(false);

  const stopHeartbeat = useCallback(() => {
    if (heartbeatRef.current) {
      clearInterval(heartbeatRef.current);
      heartbeatRef.current = undefined;
    }
  }, []);

  const connect = useCallback(() => {
    const ws = wsRef.current;
    if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
      return;
    }

    // A fresh (re)connect cancels any pending reconnect and re-arms the hook
    // after a previous disconnect().
    intentionalCloseRef.current = false;
    mountedRef.current = true;
    if (reconnectTimerRef.current) {
      clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = undefined;
    }

    setStatus("connecting");
    const socket = new WebSocket(url);

    socket.onopen = () => {
      if (!mountedRef.current) {
        socket.close();
        return;
      }
      setStatus("connected");
      // Successful connect resets the backoff counter.
      reconnectCountRef.current = 0;

      // In-band authentication (keeps the token out of the URL/logs).
      if (authToken) {
        socket.send(JSON.stringify({ type: "auth", token: authToken }));
      }

      stopHeartbeat();
      heartbeatRef.current = setInterval(() => {
        if (socket.readyState === WebSocket.OPEN) {
          socket.send(JSON.stringify({ type: "ping" }));
        }
      }, heartbeatInterval);
    };

    socket.onmessage = (event) => {
      try {
        const message = JSON.parse(event.data);
        setLastMessage(message);

        const typeHandlers = handlersRef.current.get(message.type);
        if (typeHandlers) {
          typeHandlers.forEach((handler) => handler(message.data));
        }

        const wildcardHandlers = handlersRef.current.get("*");
        if (wildcardHandlers) {
          wildcardHandlers.forEach((handler) => handler(message));
        }
      } catch (e) {
        console.error("WebSocket message parse error:", e);
      }
    };

    socket.onerror = () => {
      // onclose always follows; reconnect handling lives there.
    };

    socket.onclose = () => {
      stopHeartbeat();
      if (wsRef.current === socket) {
        wsRef.current = null;
      }
      setStatus("disconnected");

      if (intentionalCloseRef.current || !mountedRef.current) return;
      if (maxReconnects !== undefined && reconnectCountRef.current >= maxReconnects) {
        return;
      }

      // Exponential backoff with jitter, capped at ~30s.
      const attempt = reconnectCountRef.current++;
      const backoff = Math.min(reconnectInterval * 2 ** attempt, MAX_BACKOFF_MS);
      const jitter = Math.random() * backoff * 0.3;
      reconnectTimerRef.current = setTimeout(connect, backoff + jitter);
    };

    wsRef.current = socket;
  }, [url, authToken, reconnectInterval, maxReconnects, heartbeatInterval, stopHeartbeat]);

  const disconnect = useCallback(() => {
    intentionalCloseRef.current = true;
    mountedRef.current = false;
    reconnectCountRef.current = 0;
    if (reconnectTimerRef.current) {
      clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = undefined;
    }
    stopHeartbeat();
    if (wsRef.current) {
      const ws = wsRef.current;
      wsRef.current = null;
      ws.close();
    }
    setStatus("disconnected");
  }, [stopHeartbeat]);

  const subscribe = useCallback(
    (type: string, handler: MessageHandler) => {
      if (!handlersRef.current.has(type)) {
        handlersRef.current.set(type, new Set());
      }
      handlersRef.current.get(type)!.add(handler);

      return () => {
        handlersRef.current.get(type)?.delete(handler);
      };
    },
    []
  );

  const send = useCallback((message: object) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(message));
    }
  }, []);

  const subscribeToSymbol = useCallback(
    (symbols: string[], type: string = "ticker", timeframe?: string) => {
      send({
        action: "subscribe",
        type,
        symbols: Array.isArray(symbols) ? symbols : [symbols],
        timeframe,
      });
    },
    [send]
  );

  const unsubscribeFromSymbol = useCallback(
    (symbols: string[], type: string = "ticker") => {
      send({
        action: "unsubscribe",
        type,
        symbols: Array.isArray(symbols) ? symbols : [symbols],
      });
    },
    [send]
  );

  useEffect(() => {
    mountedRef.current = true;
    if (autoConnect) {
      connect();
    }
    return () => {
      // Unmount behaves like disconnect(): no reconnects, and a later
      // manual connect() (or remount) works again.
      intentionalCloseRef.current = true;
      mountedRef.current = false;
      if (reconnectTimerRef.current) {
        clearTimeout(reconnectTimerRef.current);
        reconnectTimerRef.current = undefined;
      }
      stopHeartbeat();
      if (wsRef.current) {
        const ws = wsRef.current;
        wsRef.current = null;
        ws.close();
      }
    };
  }, [autoConnect, connect, stopHeartbeat]);

  return {
    status,
    lastMessage,
    connect,
    disconnect,
    subscribe,
    send,
    subscribeToSymbol,
    unsubscribeFromSymbol,
  };
}