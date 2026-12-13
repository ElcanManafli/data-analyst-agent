import type { AnalyzeRequest, AnalyzeResponse, DatasetMeta, SampleDataset } from "./types";

const BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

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
  health: () => request<{ status: string; python_backend: string }>("/api/health"),
  samples: () => request<{ items: SampleDataset[] }>("/api/datasets/samples"),
  sample: (id: string) => request<{ dataset: DatasetMeta; id: string; file_path: string }>(`/api/datasets/sample/${id}`),
  upload: async (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<{ status: string; dataset: DatasetMeta }>("/api/upload", { method: "POST", body: form });
  },
  inspect: (file_path: string) =>
    request<import("./types").InspectResponse>("/api/inspect", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ file_path }),
    }),
  analyze: (payload: AnalyzeRequest) =>
    request<AnalyzeResponse>("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  chat: (payload: { message: string; file_path?: string | null; history: { role: string; content: string }[]; provider_mode?: string; custom_provider?: string; api_key?: string }) =>
    request<{ status: string; answer: string; payload: unknown; trace: unknown[]; executed_script?: string | null }>("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  exportObsidian: (payload: { title: string; content: string; dataset_name?: string | null }) =>
    request<{ status: string; obsidian_saved: boolean; obsidian_path?: string | null; obsidian_transport?: string | null }>("/api/obsidian/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  voiceCommand: async (payload: { audio: Blob; file_path?: string | null; dataset_id?: string | null; history: { role: string; content: string }[]; save_to_obsidian?: boolean; provider_mode?: string; custom_provider?: string; api_key?: string }) => {
    const form = new FormData();
    form.append("audio", payload.audio, "voice-command.webm");
    if (payload.file_path) form.append("file_path", payload.file_path);
    if (payload.dataset_id) form.append("dataset_id", payload.dataset_id);
    form.append("history", JSON.stringify(payload.history || []));
    form.append("save_to_obsidian", payload.save_to_obsidian ? "true" : "false");
    if (payload.provider_mode) form.append("provider_mode", payload.provider_mode);
    if (payload.custom_provider) form.append("custom_provider", payload.custom_provider);
    if (payload.api_key) form.append("api_key", payload.api_key);
    return request<{ status: string; transcript: string; answer: string; payload: unknown; trace: unknown[]; obsidian_saved?: boolean; obsidian_path?: string | null; obsidian_error?: string | null }>("/api/voice-command", {
      method: "POST",
      body: form,
    });
  },
  artifactUrl: (name: string) => `${BASE}/api/artifacts/${name}`,
};
