"use client";

import { Bed, Bus, Car, Coffee, CloudRain, MapPin, Plane, Sun, TrainFront, Utensils } from "lucide-react";
import { AlternativeActivity, Hotel, Itinerary, ItineraryDay, RouteLeg, StopEdit, TransportTools, TransferTarget } from "@/lib/types";
import { cn } from "@/lib/cn";
import { formatHour, mapsLink } from "@/lib/tripTools";
import { TransportCompare } from "./TransportCompare";

function formatDate(iso?: string | null): string | null {
  if (!iso) return null;
  const d = new Date(`${iso}T00:00:00`);
  if (Number.isNaN(d.getTime())) return null;
  return d.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });
}

const KIND_LABEL: Record<string, string> = { travel: "Travel day", leisure: "Free time" };

function LegIcon({ leg }: { leg: RouteLeg }) {
  const className = "h-3.5 w-3.5";
  if (leg.mode === "air") return <Plane className={className} />;
  if (leg.mode === "rail") return <TrainFront className={className} />;
  return leg.vehicle === "bus" ? <Bus className={className} /> : <Car className={className} />;
}

function LegBlock({ leg, label, tools, target }: { leg: RouteLeg; label: string; tools?: TransportTools; target: TransferTarget }) {
  return (
    <div className="bg-wash px-5 py-3">
      <p className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-muted">
        <LegIcon leg={leg} />
        {label}
      </p>
      <p className="mt-1 text-sm font-medium text-ink">
        {leg.available ? leg.summary || `${leg.origin} → ${leg.destination}` : `${leg.origin} → ${leg.destination} · Route unavailable`}
      </p>
      <p className="mt-0.5 text-xs text-muted">
        {leg.available ? `${leg.mode} · About ${leg.duration_hours.toFixed(1)}h · Estimated ₹${leg.cost_inr.toLocaleString("en-IN")}` : leg.reason || "Duration and fare unknown."}
        {leg.available && leg.mode !== "road" ? " · Model estimate" : ""}
      </p>
      {tools && (!leg.available || leg.duration_hours >= 2 || leg.mode !== "road") &&
        <TransportCompare key={tools.revision} tools={tools} target={target} />}
    </div>
  );
}

export function ItineraryView({ itinerary, hotels = [], incomplete = false, openDay, onOpenDay, selectedId, onMap, alternatives, pins, editStop, busy, transport }: {
  itinerary: Itinerary;
  hotels?: Hotel[];
  incomplete?: boolean;
  openDay: number | null;
  onOpenDay: (day: number | null) => void;
  selectedId: string | null;
  onMap: (day: number, item: string) => void;
  alternatives: AlternativeActivity[];
  pins?: Record<string, number>;
  editStop?: (edit: StopEdit) => Promise<boolean>;
  busy?: boolean;
  transport?: TransportTools;
}) {
  const lastDay = itinerary.days[itinerary.days.length - 1]?.day_number;

  function overnightFor(day: ItineraryDay): Hotel | null {
    if (day.overnight_hotel) return day.overnight_hotel;
    if (day.day_number === lastDay) return null;
    return hotels.find((hotel) => hotel.destination === day.destination) || null;
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between rounded-3xl bg-white px-5 py-4 shadow-card">
        <div>
          <p className="text-xs font-medium uppercase tracking-wide text-muted">Fit score</p>
          <p className="text-2xl font-semibold text-ink">{(itinerary.optimization_score * 100).toFixed(0)}%</p>
        </div>
        <div className="text-right">
          <p className="text-xs font-medium uppercase tracking-wide text-muted">{incomplete ? "Estimated subtotal" : "Estimated total"}</p>
          <p className="text-2xl font-semibold text-brand-primary">
            ₹{itinerary.total_cost_inr.toLocaleString("en-IN")}
          </p>
        </div>
      </div>

      {itinerary.days.map((day) => {
        const isOpen = openDay === day.day_number;
        const overnight = overnightFor(day);
        const date = formatDate(day.date);
        const kindLabel = day.kind ? KIND_LABEL[day.kind] : undefined;
        return (
          <div key={day.day_number} className="overflow-hidden rounded-3xl border border-line bg-white">
            <button
              type="button"
              aria-expanded={isOpen}
              onClick={() => onOpenDay(isOpen ? null : day.day_number)}
              className="flex w-full items-center justify-between gap-3 bg-white px-5 py-4 text-left hover:bg-grey-50"
            >
              <div className="min-w-0">
                <span className="font-semibold text-ink">Day {day.day_number}</span>
                {date && <span className="ml-2 text-sm text-muted">{date}</span>}
                <span className="ml-2 text-muted">— {day.destination}</span>
                {day.weather && (
                  <span
                    title={day.weather.source === "forecast" ? "Forecast" : "Typical for these dates (last year)"}
                    className={cn(
                      "ml-2 inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium",
                      day.weather.rainy ? "bg-[#e6eef2] text-[#2f5d75]" : "bg-wash text-muted"
                    )}
                  >
                    {day.weather.rainy ? <CloudRain className="h-3 w-3" /> : <Sun className="h-3 w-3" />}
                    {day.weather.rainy && day.weather.rain_chance != null ? `Rain ${day.weather.rain_chance}%` : day.weather.summary}
                    {day.weather.source !== "forecast" && " · Historical"}
                  </span>
                )}
                {kindLabel && (
                  <span className="ml-2 rounded-full bg-wash px-2 py-0.5 text-xs font-medium text-muted">{kindLabel}</span>
                )}
              </div>
              <span className="text-muted">{isOpen ? "−" : "+"}</span>
            </button>
            {isOpen && (
              <div className="divide-y divide-grey-100 border-t border-line">
                {day.travel_leg && <LegBlock leg={day.travel_leg} label={day.day_number === 1 ? "Arrival" : "Travel"}
                  tools={transport} target={{ day: day.day_number, side: "arrival" }} />}
                {day.note && day.note !== day.travel_leg?.summary && (
                  <p className="bg-wash px-5 py-3 text-sm text-muted">{day.note}</p>
                )}
                {day.items.length === 0 && (
                  <p className="px-5 py-3 text-sm text-muted">
                    {day.kind === "travel" ? "Most of today is spent getting there." : "Free day — no set plans."}
                  </p>
                )}
                {day.items.map((item, i) => {
                  const isMeal = item.kind === "meal";
                  const pinned = pins?.[item.activity_name] === day.day_number;
                  return (
                    <div key={`${item.activity_id}-${i}`} className={cn("px-4 py-3", isMeal && "bg-paper/60", selectedId === item.activity_id && "bg-selected")}>
                      <div className="flex flex-wrap items-center gap-2 sm:gap-4">
                      <span className="w-32 shrink-0 text-sm font-medium text-muted">
                        {formatHour(item.start_hour)} – {formatHour(item.end_hour)}
                      </span>
                      <span className={cn("flex flex-1 items-center gap-2", isMeal ? "text-muted" : "text-ink")}>
                        {isMeal &&
                          (item.activity_name === "Dinner" ? (
                            <Utensils className="h-4 w-4" />
                          ) : (
                            <Coffee className="h-4 w-4" />
                          ))}
                        {item.activity_name}
                      </span>
                      {!isMeal && (
                        <>
                          <span className="text-xs text-muted">{item.cost_known === false ? "Price unknown" : item.cost_inr ? `Est. ₹${item.cost_inr.toLocaleString("en-IN")} pp` : "No fee estimated"}</span>
                          {item.opening_hours_known === false && <span className="text-xs text-muted">Hours unknown</span>}
                          {item.source && <span className="text-xs text-muted">{item.source === "manual" ? "Added manually" : "Model suggestion"}</span>}
                          <span className="rounded-full bg-selected px-2 py-0.5 text-xs text-brand-primary">
                            {item.category}
                          </span>
                        </>
                      )}
                      </div>
                      {!isMeal && (
                        <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2 text-sm text-brand-primary">
                          {item.coordinates && <a href="#trip-map" onClick={() => onMap(day.day_number, item.activity_id)}
                            className="inline-flex items-center gap-1 hover:underline"><MapPin size={14} aria-hidden /> Show on map</a>}
                          <a href={mapsLink(item.activity_name, item.destination)} target="_blank" rel="noreferrer" className="hover:underline">Open in Maps</a>
                          {editStop && day.kind === "sightseeing" && (
                            <>
                              <button type="button" disabled={busy} aria-pressed={pinned}
                                onClick={() => void editStop({ day: day.day_number, activity_id: item.activity_id, unpin: pinned })}
                                className="hover:underline disabled:opacity-50">{pinned ? "Remove pin" : "Must visit"}<span className="sr-only"> {item.activity_name}</span></button>
                              {alternatives.some((place) => place.destination === day.destination) && (
                                <form onSubmit={(event) => {
                                  event.preventDefault();
                                  const activityId = new FormData(event.currentTarget).get("alternative");
                                  if (typeof activityId === "string" && activityId) void editStop({ day: day.day_number, activity_id: activityId, replace_id: item.activity_id });
                                }} className="flex max-w-full flex-wrap items-center gap-1">
                                  <select aria-label={`Alternative for ${item.activity_name}`} name="alternative" required defaultValue="" disabled={busy}
                                    className="min-w-0 max-w-full rounded-lg border bg-white px-2 py-1 text-xs text-ink">
                                    <option value="">Choose an alternative</option>
                                    {alternatives.filter((place) => place.destination === day.destination).map((place) => (
                                      <option key={place.id} value={place.id}>{place.name}</option>
                                    ))}
                                  </select>
                                  <button type="submit" disabled={busy} className="rounded-lg px-2 py-1 hover:bg-white disabled:opacity-50">Swap</button>
                                </form>
                              )}
                            </>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
                {day.departure_leg && <LegBlock leg={day.departure_leg} label="Heading home"
                  tools={transport} target={{ day: day.day_number, side: "departure" }} />}
                {overnight && (
                  <div className="bg-wash px-5 py-3">
                    <p className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-muted">
                      <Bed className="h-3.5 w-3.5" />
                      Overnight stay
                    </p>
                    <p className="mt-1 text-sm font-medium text-ink">{overnight.name}</p>
                    <p className="mt-0.5 text-xs text-muted">
                      {overnight.destination}
                      {` · ${overnight.rating.toFixed(1)}★ estimate · ₹${overnight.price_per_night_inr.toLocaleString("en-IN")}/night`}
                    </p>
                  </div>
                )}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
