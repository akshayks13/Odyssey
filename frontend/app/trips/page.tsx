"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { requestJson, type SavedTrip } from "@/lib/api";

const labels = {
  queued: "Queued", running: "Planning", failed: "Interrupted", needs_input: "Needs details", completed: "Ready",
};

export default function SavedTripsPage() {
  const [trips, setTrips] = useState<SavedTrip[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    void requestJson<SavedTrip[]>("/api/trips", { signal: controller.signal })
      .then(setTrips).catch((error: Error) => {
        if (!controller.signal.aborted) setError(error.message);
      });
    return () => controller.abort();
  }, []);
  return (
    <div className="mx-auto max-w-3xl px-4 py-12 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="font-display text-3xl font-semibold text-ink">Saved trips</h1>
        <Link href="/#plan" className="rounded-full bg-brand-primary px-4 py-2 text-sm text-white">Plan a trip</Link>
      </div>
      <p className="mt-2 text-sm text-muted">Trips are saved to this browser session. <Link className="font-medium text-brand-primary hover:underline" href="/trips/recover">Recover an older trip</Link></p>
      {error ? <p role="alert" className="mt-6 text-brand-clay">{error}</p> : trips === null ? <p role="status" className="mt-6">Loading trips…</p> : trips.length === 0 ? (
        <p className="mt-6 rounded-2xl border border-line bg-white p-5 text-muted">Your trips will appear here after you start planning.</p>
      ) : (
        <ul className="mt-6 space-y-2">
          {trips.map((trip) => (
            <li key={trip.thread_id}>
              <Link className="flex items-center justify-between gap-3 rounded-2xl border border-line bg-white p-4 hover:border-brand-primary" href={`/plan/${trip.thread_id}`}>
                <span className="min-w-0">
                  <span className="block truncate font-semibold text-ink">{trip.title}</span>
                  <span className="text-sm text-muted">{trip.sample ? "Historical sample" : trip.trip?.start_date || "Itinerary"}</span>
                </span>
                <span className="shrink-0 text-sm text-brand-primary">{labels[trip.status]}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
