"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { ArrowLeft, CalendarDays, Users } from "lucide-react";
import { AgentTimeline } from "@/components/AgentTimeline";
import { DisruptionPanel } from "@/components/DisruptionPanel";
import { EditBox, type ChatTurn } from "@/components/EditBox";
import { ItineraryEditor } from "@/components/ItineraryEditor";
import { PlanResults } from "@/components/PlanResults";
import { TripDayTools } from "@/components/TripDayTools";
import { TripActions } from "@/components/TripActions";
import { postJson, requestJson, type DisruptPayload, type QueuedRun, type TripStatus } from "@/lib/api";
import { useAgentStream } from "@/lib/useAgentStream";
import { AGENT_ORDER, STEP_LABELS, type StopEdit } from "@/lib/types";

export default function PlanPage() {
  const { threadId } = useParams<{ threadId: string }>();
  return <TripPage key={threadId} threadId={threadId} />;
}

function TripPage({ threadId }: { threadId: string }) {
  const path = `/api/trips/${encodeURIComponent(threadId)}`;
  const [status, setStatus] = useState<TripStatus | null>(null);
  const [error, setError] = useState("");
  const [answer, setAnswer] = useState("");
  const [lastMessage, setLastMessage] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const controller = useRef<AbortController | null>(null);

  const refresh = useCallback(() => {
    controller.current?.abort();
    const active = new AbortController();
    controller.current = active;
    void requestJson<TripStatus>(path, { signal: active.signal })
      .then((value) => {
        if (active.signal.aborted) return;
        setStatus(value);
        setError("");
      })
      .catch((error: Error) => {
        if (!active.signal.aborted) setError(error.message);
      });
  }, [path]);

  useEffect(() => {
    refresh();
    return () => controller.current?.abort();
  }, [refresh]);

  const job = status?.job;
  const isRunning = job?.status === "running" || job?.status === "queued";
  useEffect(() => {
    if (!isRunning) return;
    const timer = setInterval(refresh, 3500);
    return () => clearInterval(timer);
  }, [isRunning, refresh]);

  const progress = useAgentStream(threadId, job?.id ?? null, refresh);
  const plan = status?.published ?? null;
  const cities = plan?.route?.ordered_destinations ?? plan?.selected_destinations?.map((place) => place.name) ?? [];
  const trip = plan?.trip;
  const sightseeingDay = plan?.itinerary?.days.find((day) =>
    day.items.filter((item) => item.kind !== "meal").length > 1
  );
  const suggestions = [
    ...(sightseeingDay ? [`Make day ${sightseeingDay.day_number} lighter`] : []),
    ...(plan?.budget?.selected_hotels?.length ? ["Find cheaper stays"] : []),
    "What should I verify before travelling?",
  ];
  const busy = submitting || isRunning;
  const result = job?.result;
  const preview = job?.kind === "preview" && job.status === "completed" ? result : null;
  const transferTarget = job?.preview_target;
  const failure = job?.status === "failed" ? result?.message ?? "The run could not finish." : "";
  const previewFailure = job?.kind === "preview" ? failure : "";
  const clarification = job?.status === "needs_input" ? result?.reply : null;
  const turns: ChatTurn[] = [];
  if (lastMessage) turns.push({ role: "user", text: lastMessage });
  if (!busy && plan && job?.kind !== "preview" && (result?.reply || result?.summary)) {
    turns.push({ role: "assistant", text: result.reply || result.summary || "" });
  }

  async function queue(endpoint: string, data?: unknown) {
    if (busy) return false;
    setSubmitting(true);
    setError("");
    try {
      const run = await postJson<QueuedRun>(endpoint, data);
      setStatus((previous) => previous && { ...previous, job: { id: run.job_id, status: "queued", result: null } });
      refresh();
      return true;
    } catch (error) {
      setError((error as Error).message);
      return false;
    } finally {
      setSubmitting(false);
    }
  }

  async function cancel() {
    setSubmitting(true);
    try {
      await postJson(`${path}/cancel`);
      refresh();
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  async function send(message: string) {
    const accepted = await queue("/api/revise", { thread_id: threadId, message });
    if (accepted) setLastMessage(message);
    return accepted;
  }

  async function finishPreview(apply: boolean) {
    if (!job || busy) return;
    setSubmitting(true);
    setError("");
    const endpoint = `${path}/edit-preview/${encodeURIComponent(job.id)}`;
    try {
      if (apply) await postJson(`${endpoint}/apply`);
      else await requestJson(endpoint, { method: "DELETE" });
      setStatus(await requestJson<TripStatus>(path));
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  async function clarify(event: FormEvent) {
    event.preventDefault();
    if (answer.trim() && await queue("/api/plan", { thread_id: threadId, message: answer })) setAnswer("");
  }

  return (
    <div className="bg-wash">
      <header className="odyssey-trip-header border-b border-line">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-6 gap-y-4 px-4 py-5 sm:px-6 sm:py-7">
          <div className="min-w-0">
            <p className="text-sm font-semibold text-brand-primary" role="status">
              {busy ? "Planning in progress" : failure && !previewFailure ? "Planning interrupted" : clarification ? "More information needed" : plan ? "Ready to review" : error ? "Trip unavailable" : "Loading"}
            </p>
            <h1 className="mt-1 break-words font-display text-3xl font-semibold tracking-tight text-ink sm:text-4xl">
              {cities.length ? cities.join(" → ") : "Your itinerary"}
            </h1>
            {trip && (
              <p className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-muted">
                <span className="inline-flex items-center gap-1.5"><CalendarDays className="h-4 w-4" aria-hidden />{trip.duration_days} {trip.duration_days === 1 ? "day" : "days"}</span>
                <span className="inline-flex items-center gap-1.5"><Users className="h-4 w-4" aria-hidden />{trip.travellers} {trip.travellers === 1 ? "traveller" : "travellers"}</span>
              </p>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-4">
            {isRunning && <button type="button" disabled={submitting} className="text-sm text-brand-clay hover:underline" onClick={cancel}>Cancel run</button>}
            <Link href="/trips" className="inline-flex items-center gap-2 rounded-full border border-line bg-white px-3.5 py-2 text-sm font-semibold text-brand-primary transition-colors hover:bg-selected">
              <ArrowLeft className="h-4 w-4" aria-hidden /> Saved trips
            </Link>
          </div>
        </div>
      </header>
      <div className="mx-auto max-w-6xl gap-6 px-4 py-7 sm:px-6 lg:grid lg:grid-cols-[280px_minmax(0,1fr)]">
        <aside className="mb-5 space-y-3 lg:mb-0">
          {status && <TripActions threadId={threadId} revision={status.revision} plan={plan} busy={busy} onRestore={refresh} />}
          {(job || plan) && (
            <details key={job?.id ?? "saved"} open={isRunning || !job} className="rounded-2xl border border-line bg-paper p-3">
              <summary className="cursor-pointer font-semibold text-ink">Planning progress</summary>
              <div className="mt-3">
                {job ? (
                  <>
                    {progress.unavailable && <p className="mb-2 text-sm text-muted">Some planning steps could not be loaded. Reopen the trip to try again.</p>}
                    <AgentTimeline {...progress} />
                  </>
                ) : status?.sample ? (
                  <>
                    <p className="text-sm text-muted">This sample opens a saved itinerary. A live plan shows each step as it runs.</p>
                    <ol aria-label="Planner stages" className="ml-5 mt-2 list-decimal space-y-1 text-sm text-ink">
                      {AGENT_ORDER.map((agent) => <li key={agent}>{STEP_LABELS[agent]}</li>)}
                    </ol>
                  </>
                ) : <p className="text-sm text-muted">This itinerary version has no linked planning run.</p>}
              </div>
            </details>
          )}
        </aside>
        <section className="space-y-5">
          {status?.sample && <p className="rounded-2xl bg-white p-4 text-sm text-muted">Historical sample itinerary. Its dates, forecasts, and prices reflect the original example.</p>}
          {(error || (failure && !previewFailure)) && (
            <div className="rounded-2xl border border-brand-clay/30 bg-white p-4 text-sm text-brand-clay" role="alert">
              <p>{error || failure}</p>
              {failure && <button type="button" className="mt-2 font-semibold underline" disabled={busy} onClick={() => queue(`${path}/retry`)}>Retry this run</button>}
              {!status && <button type="button" className="mt-2 font-semibold underline" onClick={refresh}>Reload trip</button>}
            </div>
          )}
          {clarification && !busy && (
            <form onSubmit={clarify} className="rounded-2xl border border-line bg-white p-5">
              <label htmlFor="trip-answer" className="block font-semibold text-ink">{clarification}</label>
              <div className="mt-3 flex flex-wrap gap-2">
                <input id="trip-answer" value={answer} onChange={(event) => setAnswer(event.target.value)} maxLength={2000}
                  className="min-w-0 flex-1 rounded-full border border-line px-4 py-2 text-sm" />
                <button type="submit" disabled={!answer.trim()} className="rounded-full bg-brand-primary px-4 py-2 text-sm text-white disabled:opacity-50">Continue planning</button>
              </div>
            </form>
          )}
          {!plan && busy && (
            <div className="rounded-2xl border border-line bg-white p-8 text-center">
              <p className="font-semibold text-ink">Putting your trip together</p>
              <p className="mt-1 text-sm text-muted">You can leave this page and reopen the same run from Saved trips.</p>
            </div>
          )}
          {plan && (
            <>
              <TripDayTools key={status?.revision} plan={plan} tripId={threadId} revision={status?.revision ?? 0}
                canEdit={plan.editable !== false && !!plan.itinerary?.days.some((day) => day.kind !== "travel")} />
              {plan.editable === false
                ? <p className="rounded-2xl bg-white p-4 text-sm text-muted">This older trip was recovered for viewing and export. Start a new trip to make edits.</p>
                : <>
                  <EditBox turns={turns} suggestions={suggestions} disabled={busy} onSend={send} />
                  <ItineraryEditor key={status?.revision} plan={plan} preview={transferTarget ? null : preview}
                    failure={transferTarget ? "" : previewFailure} busy={busy}
                    onPreview={(edit) => queue(`${path}/edit-preview`, { ...edit, revision: status?.revision })}
                    onFinish={finishPreview} />
                </>}
              <PlanResults plan={plan} tripId={threadId} busy={busy}
                transport={plan.editable !== false && status ? {
                  path, revision: status.revision, target: transferTarget, plan, preview, failure: previewFailure, busy,
                  previewMode: (edit) => queue(`${path}/edit-preview`, { ...edit, revision: status.revision }),
                  finish: finishPreview,
                } : undefined}
                editStop={plan.editable === false ? undefined : (edit: StopEdit) => queue(`${path}/stops`, edit)} />
              {plan.editable !== false && <DisruptionPanel threadId={threadId} destinations={plan.selected_destinations ?? []} budgetCeiling={plan.budget?.ceiling_inr ?? 0}
                onInject={(payload: DisruptPayload) => { void queue("/api/disrupt", payload); }} disabled={busy} />}
            </>
          )}
        </section>
      </div>
    </div>
  );
}
