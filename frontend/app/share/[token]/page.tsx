"use client";

import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { PlanResults } from "@/components/PlanResults";
import { postJson, requestJson } from "@/lib/api";
import type { AgentStepEvent } from "@/lib/types";

export default function SharePage() {
  const { token } = useParams<{ token: string }>();
  const router = useRouter();
  const path = `/api/shared/${encodeURIComponent(token)}`;
  const [result, setResult] = useState<AgentStepEvent | null>(null);
  const [error, setError] = useState("");
  const [copying, setCopying] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    void requestJson<AgentStepEvent>(path, { signal: controller.signal })
      .then(setResult).catch((error: Error) => {
        if (!controller.signal.aborted) setError(error.message);
      });
    return () => controller.abort();
  }, [path]);
  async function makeCopy() {
    setCopying(true);
    setError("");
    try {
      const trip = await postJson<{ thread_id: string }>(`${path}/copy`);
      router.push(`/plan/${trip.thread_id}`);
    } catch (error) {
      setError((error as Error).message);
      setCopying(false);
    }
  }
  return (
    <div className="mx-auto max-w-4xl space-y-5 px-4 py-12 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="font-display text-3xl font-semibold text-ink">Shared itinerary</h1>
        {result && <button type="button" onClick={makeCopy} disabled={copying}
          className="rounded-full bg-brand-primary px-4 py-2 text-sm font-semibold text-white disabled:opacity-60">
          {copying ? "Copying…" : "Make a private copy"}
        </button>}
      </div>
      {error && <p role="alert" className="text-brand-clay">{error}</p>}
      {result ? <PlanResults plan={result} /> : !error && <p role="status">Loading itinerary…</p>}
    </div>
  );
}
