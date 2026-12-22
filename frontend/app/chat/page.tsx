"use client";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import dynamic from "next/dynamic";
import type { Reading } from "./reader";
import { ThreadHistory } from "./thread-history";
import { Dialogue } from "./dialogue";
import { useChatDraft } from "./use-chat-draft";
import { useCallback, useMemo, useState } from "react";
import { useDocuments, useReadingOverview } from "../lib/document-data";
import { BookOpen, FileText, History, Plus } from "lucide-react";
import { useSession, Protected } from "../ui/workspace";
import { Busy, NoBase, Notice, BaseSelect, Modal } from "../ui/common";
import { kb, useData, type Thread, type Entry, type Base } from "../lib/api";

const Reader = dynamic(() => import("./reader"), { ssr: false, loading: () => <Busy /> });

export default function Page() {
  return (
    <Protected>
      <Chat />
    </Protected>
  );
}
function Chat() {
  const {
    libraries: { data, error, reload },
  } = useSession();
  const query = useSearchParams();
  const key = query.get("entry");
  const entry = useData<Entry[]>(key && /^[a-f0-9-]{36}$/.test(key) ? "/notebook?item=" + key : null);
  if (entry.error) return <Notice error={entry.error} retry={entry.reload} />;
  if (entry.loading) return <Busy />;
  if (error) return <Notice error={error} retry={reload} />;
  if (!data) return <Busy />;
  const base = data.find((b) => b.id === query.get("base")) || data[0];
  if (!base) return <NoBase />;
  const requested = query.get("thread") || "";
  const thread = /^[a-f0-9-]{36}$/.test(requested) ? requested : "";
  const item = entry.data?.[0];
  const doc = query.get("doc");
  const at = item?.document_id === doc && item?.page && item.quote
    ? { page: item.page, quote: item.quote } : undefined;
  return <Room key={base.id} base={base} list={data} thread={thread} initial={doc ? { id: doc, at } : null} />;
}

function Room({ base, list, thread, initial }: { base: Base; list: Base[]; thread: string; initial: Reading | null }) {
  const generation = useSession().user.generation ?? "local";
  const [reading, read] = useState<Reading | null>(initial);
  const [panel, expand] = useState(true);
  const draft = useChatDraft();
  const { input, setMode, selectScope, setText, reset } = draft;
  const router = useRouter();
  const path = kb(base.id) + "/conversations";
  const url = "/chat?base=" + base.id;
  const threads = useData<Thread[]>(path, true);
  const docs = useDocuments(kb(base.id) + "/documents");
  const [show, setShow] = useState(false);
  const [search, locate] = useState<{ id: string; term: string }>();
  const [draftKey, newDraft] = useState(0);
  const ready = useMemo(() => docs.data?.filter((d) => d.status === "ready") ?? [], [docs.data]);
  const selected = ready.find((d) => d.id === reading?.id);
  const featured = selected ?? (ready.length === 1 ? ready[0] : undefined);
  const overview = useReadingOverview(featured ? kb(base.id) + "/documents/" + featured.id + "/overview" : null);
  const setDocument = useCallback((next: Reading | null) => {
    const current = new URL(window.location.href);
    current.searchParams.delete("entry");
    if (next) current.searchParams.set("doc", next.id);
    else current.searchParams.delete("doc");
    if (window.location.href !== current.href) window.history.replaceState(null, "", current);
    read(next);
  }, []);
  const showReader = useCallback((next: Reading) => {
    setDocument(next);
    expand(true);
  }, [setDocument]);
  function choose(question: string) {
    selectScope(null);
    setMode("auto");
    setText(question);
    expand(false);
    requestAnimationFrame(() => input.current?.focus());
  }
  const title = threads.data?.find((t) => t.id === thread)?.title;
  const open = useCallback((id = "", term = "") => {
    locate(term ? { id, term } : undefined);
    reset();
    setShow(false);
    if (!id) newDraft((n) => n + 1);
    router.push(url + (id ? "&thread=" + id : "") + (selected ? "&doc=" + selected.id : ""), { scroll: false });
  }, [reset, router, selected, url]);
  const history = <ThreadHistory path={path} threads={threads} active={thread} open={open} />;
  return (
    <div className={"chat-grid" + (selected ? " reading" + (panel ? " expanded" : "") : "")}>
      {selected && reading && (
        <Reader key={selected.id} selected={selected} docs={ready} current={reading}
          digest={overview.data} error={overview.error} generation={generation} busy={draft.sending} draft={draft.text}
          change={showReader} close={() => setDocument(null)} ask={choose} back={() => expand(false)} />
      )}
      <aside className="history">
        <button className="btn primary" onClick={() => open()}>
          <Plus />
          新对话
        </button>
        <h3>历史对话</h3>
        {history}
      </aside>
      <section className="room">
        <div className="room-bar">
          <BaseSelect list={list} id={base.id} change={(id) => router.push("/chat?base=" + id)} />
          {!!ready.length && (
            <button className="textbtn open-reading" aria-label="阅读与总结"
              onClick={() => showReader(selected && reading ? reading : { id: ready[0].id })}>
              <BookOpen size={16} />阅读与总结
            </button>
          )}
          <Link className="textbtn doc-count" href={"/documents?base=" + base.id}>
            <FileText size={16} />
            {ready.length} 份文档
          </Link>
          <button className="icon short" aria-label="历史对话" onClick={() => setShow(true)}>
            <History />
          </button>
          <button className="icon short" aria-label="新对话" onClick={() => open()}>
            <Plus />
          </button>
        </div>
        {docs.error ? (
          <Notice error={docs.error} retry={docs.reload} />
        ) : !docs.data ? (
          <Busy />
        ) : (
          <Dialogue
            key={thread || draftKey}
            draft={draft}
            path={path}
            base={base}
            thread={thread}
            search={search?.id === thread ? search : undefined}
            title={title}
            docs={ready}
            selected={selected}
            overview={overview.data}
            showReader={showReader}
            refresh={threads.reload}
          />
        )}
      </section>
      {show && (
        <Modal title="历史对话" close={() => setShow(false)}>
          {history}
        </Modal>
      )}
    </div>
  );
}
