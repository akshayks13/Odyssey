"use client";

import { useEffect, useState } from "react";
import { AGENT_ORDER, EDIT_AGENT, type AgentMeta, type AgentStatus, type AgentStepEvent } from "./types";

const initialStatuses = (): Record<string, AgentStatus> =>
  Object.fromEntries([...AGENT_ORDER, EDIT_AGENT].map((agent) => [agent, "pending"]));

interface AgentProgress {
  statuses: Record<string, AgentStatus>;
  messages: { agent: string; message: string; meta?: AgentMeta }[];
  liveTool: Record<string, string | null>;
  finished: boolean;
  unavailable: boolean;
}

const initialProgress = (): AgentProgress => ({
  statuses: initialStatuses(), messages: [], liveTool: {}, finished: false, unavailable: false,
});

export function useAgentStream(threadId: string, jobId: string | null, onFinish: () => void) {
  const [snapshot, setSnapshot] = useState(() => ({ jobId, progress: initialProgress() }));

  useEffect(() => {
    if (!jobId) return;
    const query = new URLSearchParams({ job_id: jobId });
    const source = new EventSource(`/api/plan/${encodeURIComponent(threadId)}/stream?${query}`);
    let errors = 0;

    source.onmessage = (frame) => {
      errors = 0;
      let event: AgentStepEvent;
      try {
        event = JSON.parse(frame.data);
      } catch {
        return;
      }
      if (event.type === "done" || event.type === "error") {
        source.close();
        setSnapshot((previous) => {
          const progress = previous.jobId === jobId ? previous.progress : initialProgress();
          const statuses = { ...progress.statuses };
          for (const agent of Object.keys(statuses)) {
            if (statuses[agent] === "running") statuses[agent] = event.type === "error" ? "error" : "done";
          }
          return { jobId, progress: { ...progress, statuses, finished: true, liveTool: {} } };
        });
        onFinish();
        return;
      }
      setSnapshot((previous) => {
        const progress = previous.jobId === jobId && event.type !== "init" ? previous.progress : initialProgress();
        const agent = event.agent;
        if (!agent) return { jobId, progress };
        if (event.type === "step_start") {
          return { jobId, progress: { ...progress, statuses: { ...progress.statuses, [agent]: "running" } } };
        }
        if (event.type === "tool_result") {
          return { jobId, progress: { ...progress, liveTool: { ...progress.liveTool, [agent]: event.tool || null } } };
        }
        if (event.type === "step_complete") {
          return { jobId, progress: {
            ...progress,
            statuses: { ...progress.statuses, [agent]: "done" },
            messages: [...progress.messages, { agent, message: event.message || "", meta: event.meta }],
            liveTool: { ...progress.liveTool, [agent]: null },
          } };
        }
        return { jobId, progress };
      });
    };

    source.onerror = () => {
      errors += 1;
      if (errors >= 2 || source.readyState === EventSource.CLOSED) {
        source.close();
        setSnapshot((previous) => ({
          jobId, progress: {
            ...(previous.jobId === jobId ? previous.progress : initialProgress()), unavailable: true,
          },
        }));
        onFinish();
      }
    };
    return () => source.close();
  }, [threadId, jobId, onFinish]);

  return snapshot.jobId === jobId ? snapshot.progress : initialProgress();
}
