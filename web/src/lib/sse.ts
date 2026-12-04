import type { ServiceScope, StructuredLogEntry, SystemOverview } from "@/types/system";
import { getApiBase } from "@/lib/api";

export type SseConnectionState = "connecting" | "connected" | "error" | "closed";

export interface SseEnvelope<TPayload = Record<string, unknown>> {
    id: string;
    channel: string;
    source: string;
    event_type: string;
    entity_id?: string | null;
    scope?: string | null;
    ts: number;
    meta?: Record<string, unknown>;
    payload: TPayload;
}

export interface SseSnapshotEvent<TData = Record<string, unknown>> {
    event: string;
    data: TData;
    terminal?: boolean;
}

export interface ChannelSubscriptionOptions<TPayload = Record<string, unknown>> {
    sources?: string[];
    scope?: string;
    events?: string[];
    onConnected?: (meta: Record<string, unknown>) => void;
    onEnvelope?: (eventName: string, envelope: SseEnvelope<TPayload>) => void;
    onSnapshot?: (snapshot: SseSnapshotEvent<TPayload>) => void;
    onShutdown?: (meta: Record<string, unknown>) => void;
    onStateChange?: (state: SseConnectionState) => void;
    onError?: (error: Event) => void;
}

export interface ServiceLogSubscriptionOptions {
    initialLines?: number;
    scope?: ServiceScope;
    onEntry: (entry: StructuredLogEntry) => void;
    onStateChange?: (state: SseConnectionState) => void;
    onError?: (error: Event) => void;
}

export interface SSEProgress {
    job_id?: string;
    status: string;
    progress?: number;
    message?: string;
    error?: string;
    [key: string]: unknown;
}

interface LegacySSECallbacks {
    onProgress?: (data: SSEProgress) => void;
    onComplete?: (data: SSEProgress) => void;
    onError?: (error: string | Event) => void;
}

export type SystatusOverviewPayload = SystemOverview;

export function getSseToken(): string | null {
    if (typeof window === "undefined") {
        return null;
    }
    try {
        const raw = window.localStorage.getItem("app-auth");
        if (!raw) {
            return null;
        }
        const parsed = JSON.parse(raw) as { state?: { token?: string } };
        return parsed?.state?.token ?? null;
    } catch {
        return null;
    }
}

export function buildChannelStreamUrl(
    channel: string,
    options?: { sources?: string[]; scope?: string }
): string {
    const query = new URLSearchParams();
    if (options?.sources && options.sources.length > 0) {
        query.set("sources", options.sources.join(","));
    }
    if (options?.scope) {
        query.set("scope", options.scope);
    }
    const token = getSseToken();
    if (token) {
        query.set("token", token);
    }
    const qs = query.toString();
    const base = `${getApiBase()}/api/v1/events/${encodeURIComponent(channel)}/stream`;
    return qs ? `${base}?${qs}` : base;
}

export function subscribeChannel<TPayload = Record<string, unknown>>(
    channel: string,
    options: ChannelSubscriptionOptions<TPayload>
): () => void {
    const {
        sources,
        scope,
        events = [],
        onConnected,
        onEnvelope,
        onSnapshot,
        onShutdown,
        onStateChange,
        onError,
    } = options;

    onStateChange?.("connecting");
    const url = buildChannelStreamUrl(channel, { sources, scope });
    const es = new EventSource(url);
    let closed = false;

    const parseJson = <T,>(raw: string): T | null => {
        try {
            return JSON.parse(raw) as T;
        } catch {
            return null;
        }
    };

    es.onopen = () => {
        if (!closed) {
            onStateChange?.("connected");
        }
    };

    es.addEventListener("connected", (event: MessageEvent<string>) => {
        if (closed) return;
        onStateChange?.("connected");
        const meta = parseJson<Record<string, unknown>>(event.data);
        if (meta) {
            onConnected?.(meta);
        }
    });

    es.addEventListener("snapshot", (event: MessageEvent<string>) => {
        if (closed) return;
        const snap = parseJson<SseSnapshotEvent<TPayload>>(event.data);
        if (snap) {
            onSnapshot?.(snap);
        }
    });

    es.addEventListener("shutdown", (event: MessageEvent<string>) => {
        if (closed) return;
        const meta = parseJson<Record<string, unknown>>(event.data) ?? {};
        onShutdown?.(meta);
        onStateChange?.("closed");
    });

    const handleEnvelopeEvent = (eventName: string, event: MessageEvent<string>) => {
        if (closed) return;
        const envelope = parseJson<SseEnvelope<TPayload>>(event.data);
        if (envelope) {
            onEnvelope?.(eventName, envelope);
        }
    };

    const listeners: Array<{ name: string; fn: (e: Event) => void }> = [];
    for (const eventName of events) {
        const fn = (e: Event) => handleEnvelopeEvent(eventName, e as MessageEvent<string>);
        es.addEventListener(eventName, fn);
        listeners.push({ name: eventName, fn });
    }

    es.onmessage = (event: MessageEvent<string>) => {
        handleEnvelopeEvent("message", event);
    };

    es.onerror = (event: Event) => {
        if (!closed) {
            onStateChange?.("error");
            onError?.(event);
        }
    };

    return () => {
        closed = true;
        for (const { name, fn } of listeners) {
            es.removeEventListener(name, fn);
        }
        es.close();
        onStateChange?.("closed");
    };
}

export function subscribeServiceLogs(
    unitId: string,
    options: ServiceLogSubscriptionOptions
): () => void {
    const { initialLines = 40, scope, onEntry, onStateChange, onError } = options;

    const query = new URLSearchParams({ initial_lines: String(initialLines) });
    if (scope) {
        query.set("scope", scope);
    }
    const token = getSseToken();
    if (token) {
        query.set("token", token);
    }
    const url = `${getApiBase()}/api/services/${encodeURIComponent(unitId)}/logs/stream?${query.toString()}`;

    onStateChange?.("connecting");
    const es = new EventSource(url);
    let closed = false;

    const handleLogMessage = (event: MessageEvent<string>) => {
        if (closed) return;
        try {
            const entry = JSON.parse(event.data) as StructuredLogEntry;
            onEntry(entry);
        } catch (err) {
            console.error("Service log SSE parse error", err);
        }
    };

    const namedListener = (e: Event) => handleLogMessage(e as MessageEvent<string>);

    es.onopen = () => {
        if (!closed) {
            onStateChange?.("connected");
        }
    };

    es.addEventListener("logs.entry", namedListener);
    es.onmessage = handleLogMessage;

    es.onerror = (event: Event) => {
        if (!closed) {
            onStateChange?.("error");
            onError?.(event);
        }
    };

    return () => {
        closed = true;
        es.removeEventListener("logs.entry", namedListener);
        es.close();
        onStateChange?.("closed");
    };
}

export function createSSE(endpoint: string, callbacks: LegacySSECallbacks): () => void {
    const normalized = endpoint.startsWith("/") ? endpoint : `/${endpoint}`;
    const token = getSseToken();
    const url = new URL(`${getApiBase()}${normalized}`);
    if (token && !url.searchParams.has("token")) {
        url.searchParams.set("token", token);
    }
    const es = new EventSource(url.toString());

    const handlePayload = (raw: string) => {
        try {
            const data = JSON.parse(raw) as SSEProgress;
            callbacks.onProgress?.(data);
            if (data.status === "completed" || data.status === "failed" || data.status === "cancelled") {
                callbacks.onComplete?.(data);
                es.close();
            }
        } catch (err) {
            console.error("SSE parse error", err);
        }
    };

    es.onmessage = (event) => handlePayload(event.data);
    es.addEventListener("snapshot", (event: MessageEvent<string>) => handlePayload(event.data));
    es.onerror = (err) => {
        callbacks.onError?.(err);
    };

    return () => {
        es.close();
    };
}
