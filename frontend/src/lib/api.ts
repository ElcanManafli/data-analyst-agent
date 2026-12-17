import type { AnalyzeResponse, ChatApiResponse, DatasetMeta, DatasetRowsResponse, InspectResponse, SampleDataset } from "./types";

const BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, { ...init, cache: "no-store" });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      detail = body.detail || body.error || detail;
    } catch {}
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return res.json() as Promise<T>;
}

export const api = {
  base: BASE,
  health: () => request<{ status: string; python_backend: string; engine?: { active: string; model: string; privacy: string; provider_mode: string; local_available: boolean; cloud_available: boolean }; defaults?: { provider_mode: string; model_name?: string } }>("/api/health"),
  samples: () => request<{ items: SampleDataset[] }>("/api/datasets/samples"),
  sample: (id: string) => request<{ dataset: DatasetMeta; id: string; file_path: string }>(`/api/datasets/sample/${id}`),
  gridRows: (payload: { file_path: string; offset: number; limit: number; search: string; sort_column?: string; sort_direction?: "asc" | "desc" }) =>
    request<DatasetRowsResponse>("/api/datasets/rows", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  upload: async (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<{ status: string; dataset: DatasetMeta }>("/api/upload", { method: "POST", body: form });
  },
  inspect: (file_path: string, signal?: AbortSignal) =>
    request<InspectResponse>("/api/inspect", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ file_path }),
      signal,
    }),
  analyze: (payload: string | { file_path: string; selected_issue_ids?: string[]; skip_cleaning?: boolean }, signal?: AbortSignal) =>
    request<AnalyzeResponse>("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(typeof payload === "string" ? { file_path: payload } : payload),
      signal,
    }),
  chat: (payload: { message: string; file_path?: string | null; history: { role: string; content: string }[]; provider_mode?: string; model_name?: string; api_key?: string | null; custom_provider?: string | null }, signal?: AbortSignal) =>
    request<ChatApiResponse>("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal,
    }),
  summaryPreview: (payload: { file_path?: string | null; user_question?: string; max_items?: number; source?: string }, signal?: AbortSignal) =>
    request<import("./types").SummaryPreviewResponse>("/api/chat/summary-preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal,
    }),
  explainApproved: (payload: { preview_id: string; preview_hash: string; selected_item_ids: string[]; user_question: string; file_path?: string | null; consent_approved: boolean; provider_mode?: string; model_name?: string; api_key?: string | null; custom_provider?: string | null }, signal?: AbortSignal) =>
    request<import("./types").ExplainApprovedResponse>("/api/chat/explain-approved", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal,
    }),
  exportObsidian: (payload: { title: string; content: string; dataset_name?: string | null }) =>
    request<{ status: string; obsidian_saved: boolean; obsidian_path?: string | null; obsidian_transport?: string | null }>("/api/obsidian/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  voiceCommand: async (payload: { audio: Blob; file_path?: string | null; dataset_id?: string | null; history: { role: string; content: string }[]; save_to_obsidian?: boolean }) => {
    const form = new FormData();
    form.append("audio", payload.audio, "voice-command.webm");
    if (payload.file_path) form.append("file_path", payload.file_path);
    if (payload.dataset_id) form.append("dataset_id", payload.dataset_id);
    form.append("history", JSON.stringify(payload.history || []));
    form.append("save_to_obsidian", payload.save_to_obsidian ? "true" : "false");
    return request<{ status: string; transcript: string; answer: string; payload: unknown; trace: unknown[]; obsidian_saved?: boolean; obsidian_path?: string | null; obsidian_error?: string | null }>("/api/voice-command", {
      method: "POST",
      body: form,
    });
  },
  artifactUrl: (name: string, format?: string) => `${BASE}/api/artifacts/${name}${format ? `?format=${encodeURIComponent(format)}` : ""}`,
  downloadArtifact: async (name: string, format?: string) => {
    const response = await fetch(`${BASE}/api/artifacts/${name}${format ? `?format=${encodeURIComponent(format)}` : ""}`, { cache: "no-store" });
    if (!response.ok) {
      let detail = `Download failed (${response.status})`;
      try {
        const body = await response.json() as { detail?: unknown; error?: unknown };
        detail = String(body.detail || body.error || detail);
      } catch {}
      throw new Error(detail);
    }
    return response.blob();
  },
};
