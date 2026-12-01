"use client";

import { useState, type FormEvent } from "react";
import { Pencil } from "lucide-react";
import type { AgentStepEvent, ItineraryDay, ManualEdit } from "@/lib/types";
import { formatHour } from "@/lib/tripTools";

type Action = ManualEdit["action"];
const actions: { label: string; value: Action }[] = [
  { value: "move", label: "Move stop to another day" },
  { value: "earlier", label: "Move stop earlier" },
  { value: "later", label: "Move stop later" },
  { value: "remove", label: "Remove stop" },
  { value: "add", label: "Add a place" },
  { value: "free", label: "Keep the whole day free" },
];
const field = "mt-1 w-full rounded-xl border bg-paper px-3 py-2 text-sm text-ink";

export function ItineraryEditor({ plan, preview, failure, busy, onPreview, onFinish }: {
  plan: AgentStepEvent;
  preview?: AgentStepEvent | null;
  failure?: string;
  busy: boolean;
  onPreview: (edit: ManualEdit) => Promise<boolean>;
  onFinish: (apply: boolean) => Promise<void>;
}) {
  const days = (plan.itinerary?.days ?? []).filter((day) => day.kind !== "travel");
  const [dayNumber, setDayNumber] = useState(days[0]?.day_number);
  const [action, setAction] = useState<Action>("move");
  const day = days.find((entry) => entry.day_number === dayNumber) ?? days[0];
  if (!day) return null;

  const stops = day.items.filter((item) => item.kind !== "meal");
  const alternatives = (plan.alternative_activities ?? []).filter((item) => item.destination === day.destination);
  const moveDays = days.filter((entry) => entry.destination === day.destination && entry.day_number !== day.day_number);
  const stopAction = action !== "add" && action !== "free";
  const available = action === "move" ? moveDays.length > 0 && stops.length > 0
    : stopAction ? stops.length >= (action === "remove" ? 1 : 2) : true;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const activity = String(data.get("activity") || "");
    const alternative = String(data.get("alternative") || "");
    const name = String(data.get("name") || "").trim();
    void onPreview({
      action, day: day.day_number,
      activity_id: activity || alternative || undefined,
      target_day: Number(data.get("target")) || undefined,
      name: name || undefined,
      duration_minutes: Number(data.get("duration")) || undefined,
    });
  }

  return (
    <section aria-labelledby="edit-schedule-title" className="rounded-3xl border bg-white p-5 sm:p-6">
      <h2 id="edit-schedule-title" className="flex items-center gap-2 font-display text-2xl font-semibold text-ink"><Pencil className="h-5 w-5 text-brand-primary" aria-hidden />Edit schedule</h2>
      <p className="mt-1 text-sm text-muted">Change one or two days at a time. Review the result before publishing it.</p>
      {failure && !busy && <p role="alert" className="mt-3 rounded-xl bg-wash px-3 py-2 text-sm text-brand-clay">{failure}</p>}
      {preview ? (
        <ChangePreview plan={plan} preview={preview} busy={busy} onFinish={onFinish} />
      ) : (
        <form key={`${day.day_number}:${action}`} onSubmit={submit} className="mt-4 grid gap-3 sm:grid-cols-2">
          <label className="text-sm font-semibold text-ink">Day to edit
            <select aria-label="Day to edit" value={day.day_number} onChange={(event) => setDayNumber(+event.target.value)} disabled={busy} className={field}>
              {days.map((entry) => <option key={entry.day_number} value={entry.day_number}>Day {entry.day_number} · {entry.destination}</option>)}
            </select>
          </label>
          <label className="text-sm font-semibold text-ink">Change
            <select aria-label="Change" value={action} onChange={(event) => setAction(event.target.value as Action)} disabled={busy} className={field}>
              {actions.map((entry) => <option key={entry.value} value={entry.value}>{entry.label}</option>)}
            </select>
          </label>
          {stopAction && available && <label className="text-sm font-semibold text-ink">Stop
            <select aria-label="Stop" name="activity" required className={field} defaultValue="" disabled={busy}>
              <option value="" disabled>Choose a stop</option>
              {stops.map((item, index) => <option key={item.activity_id} value={item.activity_id}
                disabled={((action === "move" || action === "remove") && plan.pinned_activities?.[item.activity_name] === day.day_number)
                  || (action === "earlier" && index === 0) || (action === "later" && index === stops.length - 1)}>
                {item.activity_name}
              </option>)}
            </select>
          </label>}
          {action === "move" && available && <label className="text-sm font-semibold text-ink">Move to
            <select aria-label="Move to" name="target" required className={field} disabled={busy}>
              {moveDays.map((entry) => <option key={entry.day_number} value={entry.day_number}>Day {entry.day_number} · {entry.destination}</option>)}
            </select>
          </label>}
          {action === "add" && <>
            {alternatives.length > 0 && <label className="text-sm font-semibold text-ink sm:col-span-2">Choose a suggested place
              <select name="alternative" className={field} disabled={busy}>
                <option value="">Or enter a place below</option>
                {alternatives.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select>
            </label>}
            <label className="text-sm font-semibold text-ink">Place name
              <input name="name" maxLength={120} required={alternatives.length === 0} placeholder="e.g. Tea Museum" className={field} disabled={busy} />
            </label>
            <label className="text-sm font-semibold text-ink">Minutes for a custom place
              <input name="duration" type="number" min={15} max={360} defaultValue={60} className={field} disabled={busy} />
            </label>
          </>}
          {!available && <p className="text-sm text-muted sm:col-span-2">{action === "move" ? "Moving requires a stop and another day in the same destination." : "There aren’t enough stops on this day for that change."}</p>}
          {action === "free" && <p className="text-sm text-muted sm:col-span-2">Clear scheduled stops for this day. Must-visit pins need to be removed first.</p>}
          <div className="sm:col-span-2">
            <button type="submit" disabled={busy || !available} className="rounded-full bg-brand-primary px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">
              {busy ? "Working…" : "Preview change"}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}

export function ChangePreview({ plan, preview, busy, onFinish }: {
  plan: AgentStepEvent;
  preview: AgentStepEvent;
  busy?: boolean;
  onFinish: (apply: boolean) => Promise<void>;
}) {
  const delta = preview.changes?.budget_delta_inr;
  return (
    <div className="mt-4 rounded-2xl border bg-selected p-4">
      <h3 className="font-semibold text-brand-primary">Preview · {preview.summary}</h3>
      {preview.budget && <p className="mt-1 text-sm text-muted">
        {preview.budget.unpriced_items?.length ? "Updated estimated subtotal" : "Updated estimated total"} · ₹{preview.budget.total_inr.toLocaleString("en-IN")}
      </p>}
      {!!preview.changes?.removed.length && <p className="mt-1 text-sm text-muted">Removed · {preview.changes.removed.join(", ")}</p>}
      {delta != null && <p className="mt-1 text-sm text-muted">{delta === 0 ? "Estimated cost stays the same" : `Estimated cost change · ${delta > 0 ? "+" : "−"}₹${Math.abs(delta).toLocaleString("en-IN")}`}</p>}
      {delta == null && !!preview.budget?.unpriced_items?.length && <p className="mt-1 text-sm text-muted">Some costs still need checking.</p>}
      <ul className="mt-2 divide-y">
        {preview.itinerary?.days.filter((entry) => {
          const original = plan.itinerary?.days.find((item) => item.day_number === entry.day_number);
          return original?.kind !== entry.kind || original?.travel_leg?.mode !== entry.travel_leg?.mode
              || original?.departure_leg?.mode !== entry.departure_leg?.mode || JSON.stringify(original?.items.map(schedule)) !== JSON.stringify(entry.items.map(schedule));
        }).map((entry) => <PreviewDay key={entry.day_number} day={entry} />)}
      </ul>
      {!!preview.issues?.length && <ul className="mt-2 space-y-1 text-sm text-brand-clay">{preview.issues.map((issue, index) => <li key={index}>{issue.message}</li>)}</ul>}
      <div className="mt-3 flex flex-wrap gap-2">
        <button type="button" disabled={busy} onClick={() => void onFinish(true)} className="rounded-full bg-brand-primary px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">Apply change</button>
        <button type="button" disabled={busy} onClick={() => void onFinish(false)} className="rounded-full border bg-white px-4 py-2 text-sm font-semibold text-brand-primary disabled:opacity-50">Discard preview</button>
      </div>
    </div>
  );
}

const schedule = (item: ItineraryDay["items"][number]) => [item.activity_id, item.start_hour, item.end_hour];

function PreviewDay({ day }: { day: ItineraryDay }) {
  return <li className="py-2 text-sm">
    <p className="font-semibold text-ink">Day {day.day_number} · {day.destination}</p>
    {day.items.length > 0 ? day.items.map((item) => <p key={item.activity_id} className="text-muted">
      {formatHour(item.start_hour)} – {formatHour(item.end_hour)} · {item.activity_name}
    </p>) : <p className="text-muted">Free time</p>}
  </li>;
}
