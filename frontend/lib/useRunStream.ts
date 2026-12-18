"use client";

import { useEffect, useRef, useState } from "react";
import { API_BASE } from "./format";
import { blankState, reduce, type WorkbenchState } from "./types";

export function useRunStream(runId: string | null, notebookName: string): WorkbenchState {
  const [state, setState] = useState<WorkbenchState>(blankState(notebookName));
  const seqRef = useRef(0);

  useEffect(() => {
    if (!runId) return;
    seqRef.current = 0;
    setState({ ...blankState(notebookName), run_id: runId, status: "queued" });
    const source = new EventSource(`${API_BASE}/api/runs/${runId}/stream`);
    const names = ["snapshot", "stage", "log", "outline", "eda", "ticket", "metrics", "telemetry", "diff", "verification", "error", "done"];

    const onEvent = (eventName: string) => (message: MessageEvent) => {
      const payload = JSON.parse(message.data) as Record<string, unknown>;
      const seq = typeof payload.seq === "number" ? payload.seq : null;
      if (eventName !== "snapshot" && seq != null && seq <= seqRef.current) return;
      if (seq != null) seqRef.current = seq;
      setState((current) => reduce(current, eventName, payload));
    };

    const bindings = names.map((name) => {
      const handler = onEvent(name);
      source.addEventListener(name, handler);
      return { name, handler };
    });

    source.onerror = () => {
      setState((current) => {
        if (current.status === "passed" || current.status === "failed") return current;
        return current;
      });
    };

    return () => {
      bindings.forEach(({ name, handler }) => source.removeEventListener(name, handler));
      source.close();
    };
  }, [runId, notebookName]);

  return state;
}
