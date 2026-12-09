"use client";

import { useEffect, useState } from "react";
import { CalendarDays, CheckCircle, Compass, ExternalLink, Printer } from "lucide-react";
import { exportCalendar, formatHour, localClock, mapsLink } from "@/lib/tripTools";
import type { AgentStepEvent, ItineraryDay } from "@/lib/types";

const mapsClass = "inline-flex items-center gap-1.5 font-semibold text-brand-primary underline-offset-4 hover:underline";

export function TripDayTools({ plan, tripId, revision, canEdit }: { plan: AgentStepEvent; tripId: string; revision: number; canEdit: boolean }) {
  const days = plan.itinerary?.days ?? [];
  const destinations = [...new Set(days.map((day) => day.destination))];
  const [clock, setClock] = useState(() => new Date());
  const [deviceZone] = useState(() => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC");
  const [zones, setZones] = useState<Record<string, string>>({});
  const [zoneError, setZoneError] = useState("");
  const [selectedDay, setSelectedDay] = useState<number | null>(null);
  const key = `odyssey-trip-check:${tripId}`;
  const [checked, setChecked] = useState<string[]>(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(key) ?? "null");
      return saved?.revision === revision && Array.isArray(saved.checked)
        ? saved.checked.filter((item: unknown): item is string => typeof item === "string") : [];
    } catch {
      return [];
    }
  });
  const [checkError, setCheckError] = useState("");

  useEffect(() => {
    const timer = setInterval(() => setClock(new Date()), 60_000);
    return () => clearInterval(timer);
  }, []);

  const zoneFor = (destination: string) => {
    const value = zones[destination];
    const zone = (typeof value === "string" && value.trim()) || deviceZone;
    try {
      Intl.DateTimeFormat("en", { timeZone: zone });
      return zone;
    } catch {
      return deviceZone;
    }
  };
  const today = days.find((day) => localClock(clock, zoneFor(day.destination)).date === day.date);
  const firstUpcoming = days.find((day) => !!day.date && day.date > localClock(clock, zoneFor(day.destination)).date);
  const day = days.find((item) => item.day_number === selectedDay) ?? today ?? firstUpcoming ?? days[0];
  const currentHour = day && day === today ? localClock(clock, zoneFor(day.destination)).hour : null;
  const next = day?.items.find((item) => currentHour === null || item.end_hour > currentHour);
  const ongoing = next && currentHour !== null && next.start_hour <= currentHour;
  const afterNext = ongoing ? day?.items.find((item) => item.start_hour >= next.end_hour) : null;
  const checks = days.flatMap((date) => [...date.items.filter((item) => item.kind !== "meal").map((item) => ({
    id: `${date.day_number}:${item.activity_id}`,
    name: item.activity_name,
    day: date.day_number,
    details: [
      !item.coordinates ? "address unknown" : "check location",
      item.opening_hours_known === false ? "hours unknown" : "check opening hours",
      item.cost_known === false ? "fee unknown" : "confirm fees",
      "check reservation requirements",
    ].join(" · "),
    link: mapsLink(item.activity_name, item.destination),
  })), ...(date.overnight_hotel ? [{
    id: `${date.day_number}:stay`, day: date.day_number, name: date.overnight_hotel.name,
    details: "suggested stay · confirm check-in, price and availability",
    link: mapsLink(date.overnight_hotel.name, date.destination),
  }] : []), ...[date.travel_leg, date.departure_leg].filter((leg) => leg != null).map((leg, index) => ({
    id: `${date.day_number}:travel:${index}`, day: date.day_number, name: `${leg.origin} → ${leg.destination}`,
    details: leg.available ? "confirm travel time, fares and service" : "find an available route",
    link: mapsLink(leg.destination, "", true),
  }))]);
  if (!day) return null;

  function toggleCheck(id: string) {
    const updated = checked.includes(id) ? checked.filter((entry) => entry !== id) : [...checked, id];
    setChecked(updated);
    try {
      localStorage.setItem(key, JSON.stringify({ revision, checked: updated }));
      setCheckError("");
    } catch {
      setCheckError("Checkmarks are available until you close or reload this page.");
    }
  }

  function download() {
    try {
      const inputs = Object.fromEntries(destinations.map((destination) => [
        destination, (typeof zones[destination] === "string" && zones[destination].trim()) || deviceZone,
      ]));
      for (const zone of Object.values(inputs)) {
        try {
          Intl.DateTimeFormat("en", { timeZone: zone });
        } catch {
          throw new Error(`Enter a time zone like Asia/Kolkata. “${zone}” was not recognised.`);
        }
      }
      exportCalendar(days, tripId, inputs);
      setZoneError("");
    } catch (error) {
      setZoneError((error as Error).message);
    }
  }

  return (
    <div className="space-y-4">
      <section id="today" aria-labelledby="today-title" className="rounded-3xl bg-brand-hover p-5 text-white shadow-card sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="flex items-center gap-2 text-sm font-semibold text-white/80"><Compass className="h-4 w-4" aria-hidden />{day === today ? "Today" : "Day preview"}</p>
            <h2 id="today-title" className="mt-1 font-display text-2xl font-semibold">{day.destination}</h2>
            <p className="mt-1 text-sm text-white/80">{day.date || "Date to be set"} · {zoneFor(day.destination)}</p>
          </div>
          <select aria-label="Today view day" value={day.day_number} onChange={(event) => setSelectedDay(+event.target.value)}
            className="max-w-full rounded-xl border border-white/40 bg-white px-3 py-2 text-sm text-ink">
            {days.map((entry) => <option key={entry.day_number} value={entry.day_number}>Day {entry.day_number} · {entry.destination}</option>)}
          </select>
        </div>
        <div className="mt-4 rounded-2xl bg-white p-4 text-ink">
          {next ? <>
            <p className="text-sm font-semibold text-brand-primary">{ongoing ? "On the schedule now" : currentHour !== null ? "Next up" : "First scheduled stop"}</p>
            <p className="mt-1 text-lg font-semibold">{next.activity_name}</p>
            <p className="text-sm text-muted">{formatHour(next.start_hour)} – {formatHour(next.end_hour)}
              {next.travel_minutes != null && ` · Est. ${next.travel_minutes} min from the previous stop or base`}</p>
            {next.kind !== "meal" && <a className={`${mapsClass} mt-2 text-sm`} href={mapsLink(next.activity_name, next.destination, true)} target="_blank" rel="noreferrer">
              Get directions <ExternalLink className="h-3.5 w-3.5" aria-hidden />
            </a>}
            {afterNext && <p className="mt-3 border-t pt-2 text-sm text-muted">Next up · {formatHour(afterNext.start_hour)} · {afterNext.activity_name}</p>}
          </> : <p className="font-medium">{day.items.length ? "The scheduled stops are finished for today." : "There are no timed stops on this day."}</p>}
          {day.travel_leg && <p className="mt-3 border-t pt-2 text-sm text-muted">{day.travel_leg.origin} → {day.travel_leg.destination} · {day.travel_leg.available ? `about ${day.travel_leg.duration_hours.toFixed(1)} h` : "travel time unavailable"}</p>}
          {day.departure_leg && <p className="mt-2 text-sm text-muted">Departure to {day.departure_leg.destination} · {day.departure_leg.available ? `about ${day.departure_leg.duration_hours.toFixed(1)} h` : "travel time unavailable"}</p>}
          {day.overnight_hotel && <div className="mt-3 border-t pt-2 text-sm text-muted">Suggested stay · <a className={mapsClass} href={mapsLink(day.overnight_hotel.name, day.destination, true)} target="_blank" rel="noreferrer">{day.overnight_hotel.name}</a></div>}
        </div>
        <div className="mt-4 flex flex-wrap gap-2">
          <a href="#trip-check" className="rounded-full bg-white px-3 py-2 text-sm font-semibold text-brand-hover">Trip check</a>
          {canEdit && <a href="#edit-schedule-title" className="rounded-full border border-white/45 px-3 py-2 text-sm font-semibold">Edit schedule</a>}
          <button type="button" onClick={() => window.print()} className="inline-flex items-center gap-1.5 rounded-full border border-white/45 px-3 py-2 text-sm font-semibold"><Printer className="h-4 w-4" aria-hidden />Print / save PDF</button>
        </div>
      </section>

      <section id="trip-check" aria-labelledby="trip-check-title" className="rounded-3xl border bg-white p-5 sm:p-6">
        <h2 id="trip-check-title" className="flex items-center gap-2 font-display text-2xl font-semibold text-ink"><CheckCircle className="h-5 w-5 text-brand-primary" aria-hidden />Trip check</h2>
        <p className="mt-1 text-sm text-muted">Check details before you travel. Your checkmarks are saved in this browser for this revision.</p>
        {!!plan.issues?.length && <ul className="mt-3 space-y-1 rounded-xl bg-wash p-3 text-sm text-brand-clay">{plan.issues.map((issue, index) => <li key={index}>{issue.message}</li>)}</ul>}
        {!!plan.budget?.unpriced_items?.length && <p className="mt-3 text-sm text-muted">Missing prices · {plan.budget.unpriced_items.join(", ")}</p>}
        <details className="mt-4 rounded-2xl border">
          <summary className="cursor-pointer px-4 py-3 font-semibold text-brand-primary">Stops to verify · {checks.filter((item) => checked.includes(item.id)).length} of {checks.length} checked</summary>
          {checks.length > 0 ? <ul className="divide-y border-t">
            {checks.map((item) => <li key={item.id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
              <label className="flex cursor-pointer items-start gap-3">
                <input type="checkbox" className="mt-1 h-4 w-4 accent-brand-primary" checked={checked.includes(item.id)} onChange={() => toggleCheck(item.id)} />
                <span><span className="block font-semibold text-ink">{item.name}</span><span className="block text-sm text-muted">Day {item.day} · {item.details}</span></span>
              </label>
              <a href={item.link} target="_blank" rel="noreferrer" className={`${mapsClass} text-sm`}>Look up place <ExternalLink className="h-3.5 w-3.5" aria-hidden /></a>
            </li>)}
          </ul> : <p className="border-t px-4 py-3 text-sm text-muted">There are no scheduled activities to check.</p>}
        </details>
        {checkError && <p role="status" className="mt-2 text-sm text-brand-clay">{checkError}</p>}
      </section>

      <details className="rounded-2xl border bg-white p-4">
        <summary className="cursor-pointer font-semibold text-brand-primary">Calendar export and time zones</summary>
        <p className="mt-2 text-sm text-muted">Choose the local time zone for each destination. The default is your device zone. The calendar includes dated activities and meals.</p>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          {destinations.map((destination) => <label key={destination} className="text-sm font-medium text-ink">{destination} time zone
            <input value={typeof zones[destination] === "string" ? zones[destination] : deviceZone}
              onChange={(event) => setZones({...zones, [destination]: event.target.value})}
              placeholder="Asia/Kolkata" className="mt-1 block w-full rounded-lg border px-3 py-2" />
          </label>)}
        </div>
        <button type="button" onClick={download} disabled={!days.some((entry) => entry.date && entry.items.length)} className="mt-3 inline-flex items-center gap-2 rounded-full bg-selected px-4 py-2 text-sm font-semibold text-brand-primary disabled:opacity-50">
          <CalendarDays className="h-4 w-4" aria-hidden />Download calendar (.ics)
        </button>
        {zoneError && <p role="alert" className="mt-2 text-sm text-brand-clay">{zoneError}</p>}
      </details>

      <article className="odyssey-print">
        <h1>Odyssey itinerary</h1>
        <p>{destinations.join(" → ")} · {plan.budget?.unpriced_items?.length ? "Estimated subtotal" : "Estimated total"} ₹{plan.itinerary?.total_cost_inr.toLocaleString("en-IN")}</p>
        <p>Verify times, prices and availability before travelling.</p>
        {days.map((entry) => <PrintDay key={entry.day_number} day={entry} />)}
      </article>
    </div>
  );
}

function PrintDay({ day }: { day: ItineraryDay }) {
  return (
    <section>
      <h2>Day {day.day_number} · {day.destination} {day.date && `· ${day.date}`}</h2>
      {day.travel_leg && <p>Arrival from {day.travel_leg.origin} by {day.travel_leg.mode}</p>}
      {day.note && <p>{day.note}</p>}
      {day.items.length > 0 && <ul>{day.items.map((item) => <li key={item.activity_id}>{formatHour(item.start_hour)} – {formatHour(item.end_hour)} · {item.activity_name}</li>)}</ul>}
      {day.overnight_hotel && <p>Overnight · {day.overnight_hotel.name}</p>}
      {day.departure_leg && <p>Departure to {day.departure_leg.destination} by {day.departure_leg.mode}</p>}
    </section>
  );
}
