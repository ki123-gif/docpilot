import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { ArrowDown } from "lucide-react";
import type { Base, Digest, Doc, Message } from "../lib/api";
import { Busy, Notice } from "../ui/common";
import { ChatComposer, type Insertion } from "./chat-composer";
import { ChatIntro } from "./chat-intro";
import { activeScope, createReplay, mergeMessages, questionIdeas } from "./chat-state.mts";
import { Bubble } from "./message-bubble";
import { MessageTools, ReplayDialog } from "./message-tools";
import type { Reading } from "./reader";
import type { ChatDraft } from "./use-chat-draft";
import { useChatTurn } from "./use-chat-turn";
import { useMessageHistory } from "./use-message-history";

export function Dialogue({
  base, thread, path, search, title, docs, selected, overview, showReader, draft, refresh,
}: {
  path: string;
  draft: ChatDraft;
  base: Base;
  thread: string;
  search?: { term: string };
  title?: string;
  docs: Doc[];
  selected?: Doc;
  overview?: Digest;
  showReader: (next: Reading) => void;
  refresh: () => void;
}) {
  const { mode, choice, text, setText, input } = draft;
  const targetMessage = useSearchParams().get("message");
  const log = useRef<HTMLDivElement>(null);
  const history = useMessageHistory(thread ? path + "/" + thread + "/messages" : null,
    !!targetMessage || !!search, log);
  const [insertion, remember] = useState<Insertion>();
  const [away, setAway] = useState(false);
  const follow = useRef(true);
  const scope = activeScope(mode, choice, history.data?.at(-2)?.scope);
  const missing = !!scope?.ids.some((id) => !docs.some((d) => d.id === id));
  const turn = useChatTurn({
    baseId: base.id, thread, path, draft, scope, documentId: selected?.id, missing,
    refresh, reload: history.reload,
    onStart(repeating) {
      follow.current = true;
      if (!repeating) remember(undefined);
    },
  });
  const { question, answer, saved, retry, setRetry, busy, status, error } = turn;
  const messages = useMemo(() => mergeMessages(history.data, saved), [history.data, saved]);
  const { suggestions, ideas } = questionIdeas(mode, scope, overview?.questions, messages.length > 0);

  function fillQuestion(next: string) {
    if (next !== text) remember({ was: text, now: next });
    setText(next);
    requestAnimationFrame(() => {
      input.current?.focus();
      input.current?.setSelectionRange(next.length, next.length);
    });
  }

  useEffect(() => {
    const el = log.current;
    if (el && follow.current) {
      const last = el.querySelector(".multi-answer:last-child");
      if (!question && last) {
        el.scrollTop += last.getBoundingClientRect().top - el.getBoundingClientRect().top - 12;
      } else el.scrollTop = el.scrollHeight;
    }
  }, [messages.length, answer, question]);
  useEffect(() => {
    if ((!targetMessage && !search) || !history.data) return;
    log.current?.querySelector(".search-hit")?.scrollIntoView({ block: "center" });
  }, [search, history.data, targetMessage]);

  const replay = useCallback((original: Message, edit: boolean) => {
    setRetry(createReplay(original, edit, { mode, scope, documentId: selected?.id }));
  }, [mode, scope, selected?.id, setRetry]);
  const transcript = useMemo(() => messages.map((m, i) => {
    const original = m.role === "user" ? m : messages[i - 1];
    return <Bubble
      key={m.id}
      role={m.role}
      content={m.content}
      scope={m.role === "user" ? m.scope : original?.scope}
      citations={m.citations}
      onCite={(source) => showReader({
        id: source.document_id, at: { page: source.page_number, quote: source.text },
      })}
      docs={docs}
      ungrounded={m.answered === true && !m.citations.length}
      hit={m.id === targetMessage || (!!search && m.content.toLowerCase().includes(search.term.toLowerCase()))}
      tools={<MessageTools path={path} message={m} busy={busy}
        replay={original?.role === "user" ? () => replay(original, m.role === "user") : undefined} />}
    />;
  }), [messages, docs, showReader, targetMessage, search, path, busy, replay]);

  if (history.error) return <Notice error={history.error} retry={history.reload} />;
  if (thread && !history.data) return <Busy />;
  return (
    <>
      <div
        className="log"
        ref={log}
        role="log"
        aria-label="对话内容"
        onScroll={(e) => {
          const el = e.currentTarget;
          const gap = el.scrollHeight - el.clientHeight - el.scrollTop;
          follow.current = gap < 55;
          setAway(gap > 110);
          if (el.scrollTop < 180 && gap > 110) void history.older();
        }}
      >
        <div className="log-inner">
          {history.olderError && <Notice error={history.olderError} retry={history.older} />}
          {messages.length > 0 && title && title !== messages[0].content && (
            <h2 className="thread-title">{title}</h2>
          )}
          {!messages.length && !question && (
            <ChatIntro key={scope?.task ?? mode} base={base} docs={docs} selected={selected}
              scope={scope} chat={mode === "chat"} suggestions={suggestions}
              fillQuestion={fillQuestion} showReader={showReader} />
          )}
          {transcript}
          {question && (
            <>
              <Bubble role="user" content={question} />
              <Bubble role="assistant" content={answer || status} pending />
            </>
          )}
        </div>
      </div>
      {retry && <ReplayDialog retry={retry} docs={docs} model={turn.model}
        close={() => setRetry(undefined)} submit={turn.send} />}
      <div className="compose-wrap">
        {away && <button className="to-latest" aria-label="回到最新消息" title="回到最新消息" onClick={() => {
          const el = log.current;
          if (el) el.scrollTo({ top: el.scrollHeight, behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth" });
        }}><ArrowDown size={17} /></button>}
        <Notice error={error} />
        {missing && <Notice error="所选文档已不可用，请重新选择或退出多文档。" />}
        <ChatComposer draft={draft} turn={turn} docs={docs} selected={selected} scope={scope}
          missing={missing} ideas={ideas} insertion={insertion} remember={remember}
          fillQuestion={fillQuestion} showReader={showReader} />
      </div>
    </>
  );
}
