import type { AgentStepEvent, TransferTarget, TripInfo } from "./types";

export interface DisruptPayload {
  thread_id: string;
  type: "weather" | "closure" | "transport" | "budget_cut";
  target: string;
  description: string;
  day?: number;
  new_budget_inr?: number;
}

export interface QueuedRun {
  thread_id: string;
  job_id: string;
}

export type JobStatus = "queued" | "running" | "failed" | "needs_input" | "completed";

export interface TripStatus {
  revision: number;
  sample: boolean;
  published: AgentStepEvent | null;
  job: { id: string; kind?: string; preview_target?: TransferTarget | null; status: JobStatus; result: AgentStepEvent | null } | null;
}

export interface SavedTrip {
  thread_id: string;
  title: string;
  status: JobStatus;
  trip: TripInfo | null;
  sample: boolean;
}

export interface Revision {
  number: number;
  created_at: number;
  summary: string;
}

export async function requestJson<T>(path: string, options: RequestInit = {}, timeoutMs = 15_000): Promise<T> {
  const timeout = AbortSignal.timeout(timeoutMs);
  const signal = options.signal ? AbortSignal.any([timeout, options.signal]) : timeout;
  const response = await fetch(path, { ...options, cache: "no-store", signal });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    const detail = data?.detail;
    const message = typeof detail === "string" ? detail : detail?.[0]?.msg;
    throw new Error(message || `Request failed (${response.status}).`);
  }
  return response.status === 204 ? undefined as T : response.json();
}

export function postJson<T = unknown>(path: string, body?: unknown): Promise<T> {
  return requestJson<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export async function openSample(): Promise<string> {
  const data = await postJson<{ thread_id: string }>("/api/sample");
  return data.thread_id;
}
