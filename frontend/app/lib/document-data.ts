import { useEffect, useState } from "react";
import { api, problem, useData, type Digest, type Doc } from "./api";

// A full list is still authoritative after uploads, deletes, and tab changes.
// During ingestion, refresh just the known jobs without overlapping requests.
export function useDocuments(path: string, refreshOnFocus = false) {
  const list = useData<Doc[]>(path, true);
  const { data, loading, reload, replace } = list;
  useEffect(() => {
    if (!data || loading) return;
    const documents = data;
    const active = documents.filter((d) => d.status === "processing");
    if (!active.length && !refreshOnFocus) return;
    const controller = new AbortController();
    const { signal } = controller;
    let timer: ReturnType<typeof setTimeout>;
    let polling = false;
    function schedule() {
      clearTimeout(timer);
      if (active.length && !document.hidden && !signal.aborted) timer = setTimeout(poll, 1500);
    }
    async function poll() {
      if (polling || document.hidden || signal.aborted) return;
      polling = true;
      try {
        const updates = new Map<string, Doc>();
        for (let i = 0; i < active.length; i += 50) {
          const params = new URLSearchParams({ limit: "50" });
          for (const doc of active.slice(i, i + 50)) params.append("ids", doc.id);
          const rows = await api<Doc[]>(path + "?" + params, "GET", undefined, signal);
          if (signal.aborted) return;
          for (const row of rows) updates.set(row.id, row);
        }
        // Another tab may have deleted a job. Reconcile membership from the server.
        if (active.some((doc) => !updates.has(doc.id))) return reload();
        for (const doc of active) {
          const next = updates.get(doc.id)!;
          if (next.task === doc.task && next.status === doc.status && next.retry_count === doc.retry_count &&
              next.chunk_count === doc.chunk_count && next.indexed_chunks === doc.indexed_chunks)
            updates.delete(doc.id);
        }
        if (updates.size) replace(documents.map((doc) => updates.get(doc.id) ?? doc));
        else schedule();
      } catch {
        if (!signal.aborted) reload();
      } finally {
        polling = false;
      }
    }
    function onFocus() {
      if (document.hidden) return;
      clearTimeout(timer);
      if (refreshOnFocus) reload();
      else void poll();
    }
    function onVisibility() {
      if (document.hidden) clearTimeout(timer);
      else schedule();
    }
    schedule();
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      controller.abort();
      clearTimeout(timer);
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [path, data, loading, reload, replace, refreshOnFocus]);
  return list;
}

// Ready documents are immutable. Keep only the last four successful summaries
// in this room, never in persistent storage or a shared client cache.
export function useReadingOverview(path: string | null) {
  const [recent, save] = useState<{ path: string; data: Digest }[]>([]);
  const [failure, fail] = useState<{ path: string; error: string }>();
  const cached = recent.find((item) => item.path === path);
  useEffect(() => {
    if (!path || cached) return;
    const controller = new AbortController();
    const { signal } = controller;
    api<Digest>(path, "GET", undefined, signal).then((data) => {
      if (!signal.aborted) save((items) => [{ path, data }, ...items.slice(0, 3)]);
    }, (error) => {
      if (!signal.aborted) fail({ path, error: problem(error) });
    });
    return () => controller.abort();
  }, [path, cached]);
  return { data: cached?.data, error: !cached && failure?.path === path ? failure?.error : undefined };
}
