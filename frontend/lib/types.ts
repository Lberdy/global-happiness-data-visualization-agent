export type TopCountry = {
  rang: number;
  pays: string;
  iso3: string;
  score: number;
  region: string;
};

export type Overview = {
  meta: {
    nb_lignes: number;
    nb_pays: number;
    nb_regions: number;
    annees: [number, number] | number[];
    derniere_annee: number;
    nb_pays_derniere_annee: number;
  };
  top_pays: TopCountry[];
  exemples: string[];
  service: {
    model_configured: boolean;
    model: string;
  };
};

export type Figure = {
  data: Record<string, unknown>[];
  layout: Record<string, unknown>;
};

export type ChartPayload = {
  id: string;
  title: string;
  code: string;
  dataset_id: string;
  figure: Figure;
  csv_url: string;
  created_at?: string;
};

export type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  chart?: ChartPayload | null;
  isError?: boolean;
  created_at?: string;
};

export type SessionMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  chart?: ChartPayload;
  created_at?: string;
};

export type SessionResponse = {
  id: string;
  title: string | null;
  created_at: string;
  updated_at: string;
  messages: SessionMessage[];
};

export type AgentStep = {
  id: string;
  stage: "think" | "data" | "chart" | "write" | string;
  state: "running" | "done" | "error";
  label: string;
};

export type ServerEvent =
  | { event: "session"; data: { session_id: string } }
  | { event: "status"; data: { id: string; stage: string; state: AgentStep["state"]; label: string } }
  | { event: "chart"; data: ChartPayload }
  | { event: "final"; data: { message_id: string; content: string; chart_id: string | null } }
  | { event: "error"; data: { message: string } }
  | { event: "done"; data: Record<string, never> };
