import type {
  ChartFilter,
  ExplorerPayload,
  FilteredChart,
  Overview,
  ServerEvent,
  SessionResponse,
} from "./types";

const API_BASE = (process.env.NEXT_PUBLIC_API_BASE ?? "").replace(/\/$/, "");

export function apiUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) return path;
  return `${API_BASE}${path}`;
}

async function readError(response: Response): Promise<string> {
  try {
    const body = await response.json();
    if (typeof body?.detail === "string") return body.detail;
    if (Array.isArray(body?.detail) && body.detail[0]?.msg) return body.detail[0].msg;
  } catch {
    // ignore non-JSON error bodies
  }
  return `Le serveur a répondu avec le statut ${response.status}.`;
}

export async function getOverview(signal?: AbortSignal): Promise<Overview> {
  let response: Response;
  try {
    response = await fetch(apiUrl("/api/overview"), { signal, cache: "no-store" });
  } catch (error) {
    if ((error as Error).name === "AbortError") throw error;
    throw new Error("Impossible de joindre le service de données. Vérifiez que le backend est démarré.");
  }
  if (!response.ok) throw new Error(await readError(response));
  return (await response.json()) as Overview;
}

export async function getSession(sessionId: string, signal?: AbortSignal): Promise<SessionResponse | null> {
  let response: Response;
  try {
    response = await fetch(apiUrl(`/api/sessions/${encodeURIComponent(sessionId)}`), {
      signal,
      cache: "no-store",
    });
  } catch (error) {
    if ((error as Error).name === "AbortError") throw error;
    throw new Error("Impossible de joindre le service de données.");
  }
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(await readError(response));
  return (await response.json()) as SessionResponse;
}

export async function getExplorerData(signal?: AbortSignal): Promise<ExplorerPayload> {
  let response: Response;
  try {
    response = await fetch(apiUrl("/api/explorer/data"), { signal, cache: "no-store" });
  } catch (error) {
    if ((error as Error).name === "AbortError") throw error;
    throw new Error("Impossible de joindre le service de données. Vérifiez que le backend est démarré.");
  }
  if (!response.ok) throw new Error(await readError(response));
  return (await response.json()) as ExplorerPayload;
}

export async function filterChart(
  chartId: string,
  filters: ChartFilter,
  signal?: AbortSignal,
): Promise<FilteredChart> {
  let response: Response;
  try {
    response = await fetch(apiUrl(`/api/charts/${encodeURIComponent(chartId)}/filter`), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(filters),
      signal,
      cache: "no-store",
    });
  } catch (error) {
    if ((error as Error).name === "AbortError") throw error;
    throw new Error("Impossible de joindre le serveur pour recalculer le graphique.");
  }
  if (!response.ok) throw new Error(await readError(response));
  return (await response.json()) as FilteredChart;
}

export async function streamChat(options: {
  sessionId: string | null;
  message: string;
  signal?: AbortSignal;
  onEvent: (event: ServerEvent) => void;
}): Promise<void> {
  const { sessionId, message, signal, onEvent } = options;
  let response: Response;
  try {
    response = await fetch(apiUrl("/api/chat"), {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify({ session_id: sessionId, message }),
      signal,
      cache: "no-store",
    });
  } catch (error) {
    if ((error as Error).name === "AbortError") throw error;
    throw new Error("Impossible de joindre le serveur. Vérifiez que le backend FastAPI est démarré sur le port 8000.");
  }

  if (!response.ok) throw new Error(await readError(response));
  if (!response.body) throw new Error("Le navigateur n'a pas reçu de flux de réponse.");

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  const emitBlock = (block: string) => {
    let eventName = "message";
    const dataLines: string[] = [];
    for (const rawLine of block.split(/\r?\n/)) {
      if (!rawLine || rawLine.startsWith(":")) continue;
      const colon = rawLine.indexOf(":");
      const field = colon === -1 ? rawLine : rawLine.slice(0, colon);
      let value = colon === -1 ? "" : rawLine.slice(colon + 1);
      if (value.startsWith(" ")) value = value.slice(1);
      if (field === "event") eventName = value;
      else if (field === "data") dataLines.push(value);
    }
    if (!dataLines.length) return;
    let data: unknown;
    try {
      data = JSON.parse(dataLines.join("\n"));
    } catch {
      return;
    }
    onEvent({ event: eventName, data } as ServerEvent);
  };

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      // SSE blocks are separated by a blank line (\n\n or \r\n\r\n).
      let boundary = buffer.search(/\r?\n\r?\n/);
      while (boundary !== -1) {
        const block = buffer.slice(0, boundary);
        const match = buffer.slice(boundary).match(/^\r?\n\r?\n/);
        buffer = buffer.slice(boundary + (match ? match[0].length : 2));
        emitBlock(block);
        boundary = buffer.search(/\r?\n\r?\n/);
      }
    }
    buffer += decoder.decode();
    if (buffer.trim()) emitBlock(buffer);
  } catch (error) {
    if ((error as Error).name === "AbortError") throw error;
    // Connection cut mid-stream (server stopped, proxy timeout, network drop...).
    throw new Error(
      "La connexion au serveur a été interrompue avant la fin de la réponse. Vérifiez que le backend est démarré, puis réessayez.",
    );
  } finally {
    reader.releaseLock();
  }
}
