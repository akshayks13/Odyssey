"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { postJson, requestJson, type Revision } from "@/lib/api";
import type { AgentStepEvent } from "@/lib/types";

export function TripActions({ threadId, revision, plan, busy, onRestore }: {
  threadId: string;
  revision: number;
  plan: AgentStepEvent | null;
  busy: boolean;
  onRestore: () => void;
}) {
  const router = useRouter();
  const path = `/api/trips/${encodeURIComponent(threadId)}`;
  const [history, setHistory] = useState<Revision[] | null>(null);
  const [shareLink, setShareLink] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [working, setWorking] = useState(false);
  const locked = busy || working;

  async function act(operation: () => Promise<void>) {
    setWorking(true);
    setNotice("");
    setError("");
    try {
      await operation();
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setWorking(false);
    }
  }

  function exportPlan() {
    const blob = new Blob([JSON.stringify(plan, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "odyssey-itinerary.json";
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  }

  const button = "rounded-full border border-line bg-white px-3 py-1.5 text-sm font-medium text-ink hover:bg-wash disabled:opacity-50";
  return (
    <details className="rounded-2xl border border-line bg-white p-4">
      <summary className="cursor-pointer font-semibold text-ink">Manage trip</summary>
      <div className="mt-3 flex flex-wrap gap-2">
        {plan && <>
          <button className={button} type="button" onClick={exportPlan}>Export JSON</button>
          <button className={button} type="button" disabled={locked} onClick={() => act(async () => {
            setHistory(history ? null : await requestJson<Revision[]>(`${path}/revisions`));
          })}>{history ? "Hide history" : "Revision history"}</button>
          <button className={button} type="button" disabled={locked} onClick={() => act(async () => {
            const { token } = await postJson<{ token: string }>(`${path}/share`);
            setShareLink(`${window.location.origin}/share/${token}`);
          })}>Create view-only link</button>
          <button className={button} type="button" disabled={locked} onClick={() => act(async () => {
            await requestJson(`${path}/share`, { method: "DELETE" });
            setShareLink("");
            setNotice("Share link revoked.");
          })}>Revoke link</button>
        </>}
        <button className={button} type="button" disabled={locked} onClick={() => {
          if (window.confirm("Delete this trip, including its revision history and share link?")) {
            void act(async () => {
              await requestJson(path, { method: "DELETE" });
              try {
                localStorage.removeItem(`odyssey-places:${threadId}`);
                localStorage.removeItem(`odyssey-trip-check:${threadId}`);
              } catch {
                // Browser storage can be unavailable in private sessions.
              }
              router.push("/trips");
            });
          }
        }}>Delete trip</button>
      </div>
      {shareLink && (
        <div className="mt-3 space-y-2">
          <label htmlFor="share-link" className="block text-sm text-muted">Anyone with this link can view the itinerary for seven days.</label>
          <input id="share-link" readOnly value={shareLink} onFocus={(event) => event.target.select()} className="w-full rounded-lg border border-line p-2 text-sm" />
          <button className={button} type="button" onClick={() => act(async () => {
            await navigator.clipboard.writeText(shareLink);
            setNotice("Link copied.");
          })}>Copy link</button>
        </div>
      )}
      {history && (
        <ul className="mt-3 space-y-2">
          {history.map((item) => (
            <li className="flex items-center justify-between gap-2 border-t border-line pt-2 text-sm" key={item.number}>
              <span>Revision {item.number} · {item.summary}</span>
              {item.number === revision ? <span className="text-muted">Current</span> : (
                <button type="button" className={button} disabled={locked} onClick={() => act(async () => {
                  await postJson(`${path}/revisions/${item.number}/restore`);
                  setHistory(await requestJson<Revision[]>(`${path}/revisions`));
                  onRestore();
                })}>Restore</button>
              )}
            </li>
          ))}
        </ul>
      )}
      {notice && <p role="status" className="mt-3 text-sm text-brand-primary">{notice}</p>}
      {error && <p role="alert" className="mt-3 text-sm text-brand-clay">{error}</p>}
    </details>
  );
}
