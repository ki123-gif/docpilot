import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";
import { api, problem, useData, type Message } from "../lib/api";

// Search and saved-message jumps require the full timeline to locate the target.
// Normal entry needs only the latest 20 pairs. Older pages are bounded by the
// first visible position, so later appends cannot shift the requested range.
export function useMessageHistory(path: string | null, locate: boolean, log: RefObject<HTMLDivElement | null>) {
  const history = useData<Message[]>(path && !locate ? path + "?latest=true&limit=40" : path, locate);
  const { data, loading, replace } = history;
  const pending = useRef<AbortController | null>(null);
  const anchor = useRef<{ node: Element; top: number } | null>(null);
  const [error, setError] = useState("");
  useEffect(() => () => {
    pending.current?.abort();
    pending.current = null;
  }, [path, locate, data, loading]);
  useLayoutEffect(() => {
    const previous = anchor.current;
    if (previous && log.current?.contains(previous.node)) {
      log.current.scrollBy(0, previous.node.getBoundingClientRect().top - previous.top);
    }
    anchor.current = null;
  }, [data, log]);
  async function older() {
    if (!path || locate || !data?.length || loading || pending.current) return;
    const end = data[0].position - 1;
    if (!(end > 0)) return;
    const limit = Math.min(end, 100);
    const ctrl = new AbortController();
    pending.current = ctrl;
    try {
      const rows = await api<Message[]>(path + "?offset=" + (end - limit) + "&limit=" + limit,
        "GET", undefined, ctrl.signal);
      if (ctrl.signal.aborted) return;
      const node = log.current?.querySelector(".bubble");
      if (node) anchor.current = { node, top: node.getBoundingClientRect().top };
      setError("");
      replace([...rows, ...data]);
    } catch (e) {
      if (!ctrl.signal.aborted) setError(problem(e));
    } finally {
      if (pending.current === ctrl) pending.current = null;
    }
  }
  return { ...history, older, olderError: error };
}
