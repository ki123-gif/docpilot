import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, ApiError, problem, stream, type Message, type Scope, type Thread } from "../lib/api";
import { useSession } from "../ui/workspace";
import { turnRequest, type Replay } from "./chat-state.mts";
import type { ChatDraft } from "./use-chat-draft";

export function useChatTurn({
  baseId, thread, path, draft, scope, documentId, missing, onStart, refresh, reload,
}: {
  baseId: string;
  thread: string;
  path: string;
  draft: ChatDraft;
  scope?: Scope;
  documentId?: string;
  missing: boolean;
  onStart: (repeating: boolean) => void;
  refresh: () => void;
  reload: () => void;
}) {
  const { text, setText, input, setSending, mode } = draft;
  const generation = useSession().user.generation ?? "local";
  const model = generation === "local" ? "本地模型"
    : generation === "deepseek-v4-pro" ? "DeepSeek V4 Pro" : "DeepSeek Flash";
  const [question, ask] = useState(""),
    [answer, show] = useState(""),
    [error, setError] = useState(""),
    [status, report] = useState("");
  const [retry, setRetry] = useState<Replay>();
  const [saved, commit] = useState<Message[]>([]);
  const active = useRef<AbortController | null>(null);
  const mounted = useRef(true);
  const draftId = useRef("");

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      active.current?.abort();
    };
  }, []);

  async function send(e: FormEvent, repeat?: Replay) {
    e.preventDefault();
    const turn = turnRequest(text, { mode, documentId, scope }, repeat);
    const { question: value, scope: requested } = turn;
    if (!value || active.current || (!repeat && missing)) return;
    const ctrl = new AbortController();
    active.current = ctrl;
    const { signal } = ctrl;
    setError("");
    if (repeat) setRetry(undefined);
    else setText("");
    onStart(!!repeat);
    setSending(true);
    ask(value);
    show("");
    report(requested ? requested.task === "compare" ? "正在本机对比文档…" : "正在检索所选文档…" : "正在准备回答…");
    let id = thread || draftId.current;
    try {
      if (!id) {
        id = (await api<Thread>(path, "POST", {}, signal)).id;
        draftId.current = id;
        refresh();
      }
      const target = path + "/" + id + "/messages";
      const generate = () =>
        stream(target, turn, signal, (part) => show((previous) => previous + part), generation);
      let result;
      // A 409 with remaining chunks is returned before streaming or saving a turn.
      // Repeating that request continues its exact document scope, unlike /index.
      for (;;) {
        try {
          result = await generate();
          break;
        } catch (e) {
          if (!(e instanceof ApiError && e.status === 409 && e.remaining && e.remaining > 0)) throw e;
          report("正在建立索引，剩余 " + e.remaining + " 个片段…");
        }
      }
      commit((previous) => [...previous, result.question, result.answer]);
      if (!thread && !signal.aborted) {
        const current = new URL(window.location.href);
        current.searchParams.set("base", baseId);
        current.searchParams.set("thread", id);
        window.history.replaceState(null, "", current);
      }
    } catch (e) {
      if (!mounted.current) return;
      if (e instanceof ApiError && e.status === 404) draftId.current = "";
      if (!repeat) setText(value);
      else if (repeat.edit && !signal.aborted) setRetry(repeat);
      setError(signal.aborted ? "已停止生成。" : problem(e));
      if (thread) {
        commit([]);
        reload();
      }
    } finally {
      refresh();
      active.current = null;
      if (mounted.current) {
        setSending(false);
        ask("");
        show("");
        input.current?.focus();
      }
    }
  }

  return {
    question, answer, status, error, saved, retry, setRetry, send, model, generation,
    busy: !!question, stop: () => active.current?.abort(),
  };
}
