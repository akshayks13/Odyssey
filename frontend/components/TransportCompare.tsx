"use client";

import { useState } from "react";
import { requestJson } from "@/lib/api";
import type { RouteLeg, TransportTools, TransferTarget } from "@/lib/types";
import { ChangePreview } from "./ItineraryEditor";

type Option = RouteLeg & { journey_hours: number | null };
type Comparison = { current: Option; alternatives: Option[] };

const label = (leg: RouteLeg) => leg.mode === "air" ? "Flight" : leg.mode === "rail" ? "Train"
  : ({ own_car: "Own car", taxi: "Taxi", bus: "Bus", tempo_traveller: "Tempo traveller" }[leg.vehicle ?? ""] ?? "Road");
const money = (value: number) => `₹${Math.round(value).toLocaleString("en-IN")}`;
function duration(hours: number) {
  const minutes = Math.round(hours * 60);
  return [minutes >= 60 ? `${Math.floor(minutes / 60)} hr` : "", minutes % 60 || minutes === 0 ? `${minutes % 60} min` : ""].filter(Boolean).join(" ");
}

export function TransportCompare({ tools, target }: { tools: TransportTools; target: TransferTarget }) {
  const [comparison, setComparison] = useState<Comparison | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const matches = tools.target?.day === target.day && tools.target.side === target.side;
  const preview = matches ? tools.preview : null;

  async function load() {
    if (loading || comparison) return;
    setLoading(true);
    setError("");
    try {
      const query = new URLSearchParams({ day: String(target.day), side: target.side, revision: String(tools.revision) });
      setComparison(await requestJson<Comparison>(`${tools.path}/transport-options?${query}`, {}, 45_000));
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <details open={Boolean(preview || (matches && tools.failure)) || undefined} className="mt-3 rounded-xl border border-line bg-white">
      <summary className="cursor-pointer px-3 py-2 text-sm font-semibold text-brand-primary">Compare options</summary>
      <div className="border-t px-3 py-3">
        {preview ? <ChangePreview plan={tools.plan} preview={preview} busy={tools.busy} onFinish={tools.finish} /> : <>
          <p className="mb-2 text-xs text-muted">Estimated group costs and journey times, including planning buffers. Check fares and service before travelling.</p>
          {matches && tools.failure && <p role="alert" className="my-2 text-sm text-brand-clay">{tools.failure}</p>}
          {error && <p role="alert" className="my-2 text-sm text-brand-clay">{error}</p>}
          {!comparison ? (
            <button type="button" onClick={() => void load()} disabled={loading} className="text-sm font-semibold text-brand-primary hover:underline disabled:opacity-60">
              {loading ? "Checking options…" : error ? "Retry estimates" : "Show estimates"}
            </button>
          ) : (
            <ul className="divide-y">
              {[comparison.current, ...comparison.alternatives].map((option, index) => {
                const time = option.journey_hours === null || comparison.current.journey_hours === null
                  ? null : Math.round((option.journey_hours - comparison.current.journey_hours) * 60) / 60;
                const cost = Math.round(option.cost_inr - comparison.current.cost_inr);
                return <li key={option.mode} className="flex flex-wrap items-center justify-between gap-2 py-2">
                  <div>
                    <p className="text-sm font-semibold text-ink">{label(option)}{index === 0 && <span className="ml-2 text-xs text-brand-primary">In your plan</span>}</p>
                    <p className="text-sm text-muted">{option.journey_hours === null ? "Estimate unavailable"
                      : `About ${duration(option.journey_hours)} · ${money(option.cost_inr)}`}</p>
                    {option.source === "fixture" && <p className="text-xs text-muted">Sample estimate</p>}
                    {index > 0 && time !== null && <p className="text-xs text-muted">
                      {time === 0 ? "Same time" : `${duration(Math.abs(time))} ${time < 0 ? "faster" : "slower"}`} · {cost === 0 ? "Same cost" : `${money(Math.abs(cost))} ${cost < 0 ? "less" : "more"}`}
                    </p>}
                  </div>
                  {index > 0 && <button type="button" disabled={tools.busy} onClick={() => void tools.previewMode({ ...target, action: "transport", mode: option.mode })}
                    className="rounded-full border border-line px-3 py-1.5 text-sm font-semibold text-brand-primary hover:bg-selected disabled:opacity-50">
                    Preview {label(option).toLowerCase()}
                  </button>}
                </li>;
              })}
              {comparison.alternatives.length === 0 && <li className="pt-2 text-sm text-muted">There are no usable alternative estimates for this transfer.</li>}
            </ul>
          )}
        </>}
      </div>
    </details>
  );
}
