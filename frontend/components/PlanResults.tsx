"use client";

import { useCallback, useMemo, useState } from "react";
import { Bookmark, CloudRain, Info } from "lucide-react";
import type { AgentStepEvent, AlternativeActivity, StopEdit, TransportTools } from "@/lib/types";
import { BudgetChart } from "./BudgetChart";
import { ItineraryView } from "./ItineraryView";
import { MapView, type MapStop } from "./MapView";

export function PlanResults({ plan, tripId, editStop, busy, transport }: {
  plan: AgentStepEvent;
  tripId?: string;
  editStop?: (edit: StopEdit) => Promise<boolean>;
  busy?: boolean;
  transport?: TransportTools;
}) {
  const [openDay, setOpenDay] = useState<number | null>(transport?.target?.day ?? plan.itinerary?.days[0]?.day_number ?? null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [mapDay, setMapDay] = useState<number | null>(null);
  const [saveError, setSaveError] = useState("");
  const storageKey = tripId ? `odyssey-places:${tripId}` : null;
  const [saved, setSaved] = useState<AlternativeActivity[]>(() => {
    if (!storageKey || typeof window === "undefined") return [];
    try {
      const data: unknown = JSON.parse(localStorage.getItem(storageKey) || "[]");
      return Array.isArray(data) ? data.filter((item) => item && typeof item.name === "string" && typeof item.id === "string") : [];
    } catch {
      return [];
    }
  });
  const stops = useMemo(() => (plan.itinerary?.days ?? []).flatMap((day) =>
    day.items.flatMap((item) => item.kind !== "meal" && item.coordinates
      ? [{ id: item.activity_id, name: item.activity_name, day: day.day_number, coordinates: item.coordinates }] : [])
  ), [plan.itinerary]);
  const visibleStops = useMemo(() => mapDay ? stops.filter((stop) => stop.day === mapDay) : stops, [mapDay, stops]);
  const selectStop = useCallback((stop: MapStop) => {
    setSelectedId(stop.id);
    setOpenDay(stop.day);
  }, []);

  function toggleSaved(place: AlternativeActivity) {
    if (!storageKey) return;
    const next = saved.some((item) => item.id === place.id)
      ? saved.filter((item) => item.id !== place.id)
      : [...saved, place];
    try {
      localStorage.setItem(storageKey, JSON.stringify(next));
      setSaved(next);
      setSaveError("");
    } catch {
      setSaveError("This browser couldn’t update your saved places.");
    }
  }

  if (!plan.itinerary) return null;
  const destinations = plan.selected_destinations ?? [];
  const alternatives = plan.alternative_activities ?? [];
  const changes = plan.changes;
  const budgetDelta = changes?.budget_delta_inr ?? 0;
  const forecastRain = plan.itinerary.days.filter((day) => day.weather?.rainy && day.weather.source === "forecast");
  return (
    <div className="space-y-5">
      {!!plan.assumptions?.length && (
        <p className="flex gap-2 rounded-2xl border border-line bg-white p-4 text-sm text-muted">
          <Info className="h-5 w-5 shrink-0" aria-hidden /> Assumptions include {plan.assumptions.join(", ")}.
        </p>
      )}
      {plan.valid === false && (
        <div className="rounded-2xl border border-brand-clay/30 bg-white p-4 text-sm text-ink">
          <h2 className="font-semibold text-brand-clay">Issues to resolve before travelling</h2>
          <ul className="ml-5 mt-2 list-disc space-y-1">
            {plan.issues?.map((issue, index) => <li key={`${issue.type}-${index}`}>{issue.message}</li>)}
          </ul>
        </div>
      )}
      {forecastRain.length > 0 && (
        <p className="flex gap-2 rounded-2xl border border-line bg-white p-4 text-sm text-muted">
          <CloudRain className="h-5 w-5 shrink-0" aria-hidden />
          Forecast rain on {forecastRain.map((day) => `day ${day.day_number} in ${day.destination}`).join(", ")}.
        </p>
      )}
      {!!plan.unscheduled_interests?.length && (
        <p className="rounded-2xl border border-line bg-white p-4 text-sm text-muted">
          <strong className="text-ink">Still to fit in</strong> · {plan.unscheduled_interests.join(", ")}.
        </p>
      )}
      {changes && (changes.added.length > 0 || changes.removed.length > 0 || changes.rescheduled.length > 0 || Boolean(changes.budget_delta_inr)) && (
        <div className="rounded-2xl border border-line bg-selected p-4 text-sm text-ink">
          <h2 className="font-semibold">Changes in this revision</h2>
          {!!changes.added.length && <p>Added {changes.added.join(", ")}</p>}
          {!!changes.removed.length && <p>Removed {changes.removed.join(", ")}</p>}
          {!!changes.rescheduled.length && <p>Rescheduled {changes.rescheduled.join(", ")}</p>}
          {budgetDelta !== 0 && <p>Estimated cost {budgetDelta > 0 ? "increased" : "decreased"} by ₹{Math.abs(budgetDelta).toLocaleString("en-IN")}</p>}
        </div>
      )}
      {destinations.length > 0 && (
        <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3">
          {destinations.map((destination) => (
            <li key={destination.name} className="rounded-2xl border border-line bg-white px-3 py-2">
              <p className="text-sm font-medium text-ink">{destination.name}</p>
              {destination.source && !["mapbox", "osm"].includes(destination.source) && <p className="text-xs text-muted">Location estimate</p>}
              {destination.weather_summary && <p className="text-xs leading-snug text-muted">{destination.weather_summary}</p>}
            </li>
          ))}
        </ul>
      )}
      <MapView destinations={destinations} route={plan.route ?? null} stops={visibleStops} selectedId={selectedId} onSelect={selectStop} dayView={mapDay !== null}
        filter={stops.length > 0 && <select aria-label="Map day" className="rounded-lg border bg-paper px-2 py-1 text-sm text-ink"
          value={mapDay ?? ""} onChange={(event) => { setMapDay(Number(event.target.value) || null); setSelectedId(null); }}>
          <option value="">All days</option>
          {[...new Set(stops.map((stop) => stop.day))].map((day) => <option key={day} value={day}>Day {day}</option>)}
        </select>} />
      <ItineraryView itinerary={plan.itinerary} hotels={plan.budget?.selected_hotels ?? []}
        incomplete={Boolean(plan.budget?.unpriced_items?.length)} openDay={openDay} onOpenDay={setOpenDay} selectedId={selectedId}
        onMap={(day, id) => { setMapDay(day); setSelectedId(id); }} alternatives={alternatives}
        pins={plan.pinned_activities} editStop={editStop} busy={busy} transport={transport} />
      {(alternatives.length > 0 || saved.length > 0) && (
        <section className="rounded-2xl border bg-white p-4">
          <details>
            <summary className="cursor-pointer font-semibold text-ink">Alternative & saved places</summary>
            {saveError && <p role="alert" className="mt-2 text-sm text-brand-clay">{saveError}</p>}
            <ul className="mt-2 divide-y">
              {[...saved, ...alternatives.filter((place) => !saved.some((item) => item.id === place.id))].map((place) => {
                const isSaved = saved.some((item) => item.id === place.id);
                return <li key={place.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
                  <div>
                    <p className="font-medium text-ink">{place.name}</p>
                    <p className="text-sm text-muted">{place.destination} · {place.category} · {place.cost_known
                      ? (place.cost_inr ? `Est. ₹${place.cost_inr.toLocaleString("en-IN")} per person` : "No fee estimated") : "Price unknown"}</p>
                  </div>
                  {tripId && <button type="button" aria-pressed={isSaved} aria-label={`${isSaved ? "Unsave" : "Save"} ${place.name}`}
                    onClick={() => toggleSaved(place)} className="inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-sm text-brand-primary aria-pressed:bg-selected">
                    <Bookmark className="h-4 w-4" aria-hidden />{isSaved ? "Saved" : "Save for later"}
                  </button>}
                </li>;
              })}
            </ul>
          </details>
        </section>
      )}
      {plan.budget && <BudgetChart budget={plan.budget} />}
    </div>
  );
}
