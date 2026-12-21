"use client";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import dynamic from "next/dynamic";
import type { Reading } from "./reader";
import Markdown from "./markdown";
import { ScopePicker, overviewQuestion } from "./scope-picker";
import { ThreadHistory } from "./thread-history";
import { MessageTools, ReplayDialog, type Replay } from "./message-tools";
import { useState, useRef, useEffect, type FormEvent } from "react";
import {
  ArrowUp,
  ArrowDown,
  CornerDownLeft,
  Lightbulb,
  Undo2,
  BookOpen,
  MessagesSquare,
  ChevronDown,
  FileText,
  History,
  Plus,
  Square,
  Upload,
} from "lucide-react";
import { useSession, Protected } from "../ui/workspace";
import { Busy, NoBase, Notice, Mark, BaseSelect, Modal } from "../ui/common";
import {
  api,
  kb,
  useData,
  stream,
  ApiError,
  problem,
  indexBase,
  isPdf, isImage, unitOf, scopeName, scopeFiles, type Scope,
  type ChatMode,
  type Digest,
  type Thread,
  type Doc,
  type Entry,
  type Message,
  type Source,
  type Base,
} from "../lib/api";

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
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const input = useRef<HTMLTextAreaElement>(null);
  const router = useRouter();
  const path = kb(base.id) + "/conversations";
  const url = "/chat?base=" + base.id;
  const threads = useData<Thread[]>(path, true);
  const docs = useData<Doc[]>(kb(base.id) + "/documents", true);
  const [show, setShow] = useState(false);
  const [search, locate] = useState<{ id: string; term: string }>();
  const [draft, newDraft] = useState(0);
  const [mode, setMode] = useState<ChatMode>("auto");
  const [choice, selectScope] = useState<Scope | null>();
  const ready = docs.data?.filter((d) => d.status === "ready") || [];
  const selected = ready.find((d) => d.id === reading?.id);
  const featured = selected ?? (ready.length === 1 ? ready[0] : undefined);
  const overview = useData<Digest>(featured ? kb(base.id) + "/documents/" + featured.id + "/overview" : null);
  function setDocument(next: Reading | null) {
    const current = new URL(window.location.href);
    current.searchParams.delete("entry");
    if (next) current.searchParams.set("doc", next.id);
    else current.searchParams.delete("doc");
    if (window.location.href !== current.href) window.history.replaceState(null, "", current);
    read(next);
  }
  function showReader(next: Reading) {
    setDocument(next);
    expand(true);
  }
  function choose(question: string) {
    selectScope(null);
    setMode("auto");
    setText(question);
    expand(false);
    requestAnimationFrame(() => input.current?.focus());
  }
  const title = threads.data?.find((t) => t.id === thread)?.title;
  function open(id = "", term = "") {
    locate(term ? { id, term } : undefined);
    selectScope(undefined);
    setShow(false);
    setText("");
    setSending(false);
    setMode("auto");
    if (!id) newDraft((n) => n + 1);
    router.push(url + (id ? "&thread=" + id : "") + (selected ? "&doc=" + selected.id : ""), { scroll: false });
  }
  const history = <ThreadHistory path={path} threads={threads} active={thread} open={open} />;
  return (
    <div className={"chat-grid" + (selected ? " reading" + (panel ? " expanded" : "") : "")}>
      {selected && reading && (
        <Reader key={selected.id} selected={selected} docs={ready} current={reading}
          digest={overview.data} error={overview.error} generation={generation} busy={sending} draft={text}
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
            key={thread || draft}
            base={base}
            thread={thread}
            search={search?.id === thread ? search : undefined}
            title={title}
            docs={ready}
            selected={selected}
            choice={choice}
            selectScope={selectScope}
            overview={overview.data}
            showReader={showReader}
            text={text}
            setText={setText}
            setSending={setSending}
            input={input}
            mode={mode}
            setMode={setMode}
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

function Dialogue({
  base,
  thread,
  search,
  title,
  docs,
  selected,
  choice,
  selectScope,
  overview,
  showReader,
  text,
  setText,
  setSending,
  input,
  mode,
  setMode,
  refresh,
}: {
  base: Base;
  thread: string;
  search?: { term: string };
  title?: string;
  docs: Doc[];
  selected?: Doc;
  choice?: Scope | null;
  selectScope: (scope: Scope | null) => void;
  overview?: Digest;
  showReader: (next: Reading) => void;
  text: string;
  setText: (text: string) => void;
  setSending: (busy: boolean) => void;
  input: React.RefObject<HTMLTextAreaElement | null>;
  mode: ChatMode;
  setMode: (mode: ChatMode) => void;
  refresh: () => void;
}) {
  const path = kb(base.id) + "/conversations";
  const generation = useSession().user.generation ?? "local";
  const targetMessage = useSearchParams().get("message");
  const chat = mode === "chat";
  const model = generation === "local" ? "本地模型"
    : generation === "deepseek-v4-pro" ? "DeepSeek V4 Pro" : "DeepSeek Flash";
  const history = useData<Message[]>(thread ? path + "/" + thread + "/messages" : null, true);
  const [question, ask] = useState(""),
    [answer, show] = useState(""),
    [error, setError] = useState(""),
    [status, report] = useState("");
  const [retry, setRetry] = useState<Replay>();
  const [inspire, setInspire] = useState(false);
  const [insertion, remember] = useState<{ was: string; now: string }>();
  const [away, setAway] = useState(false);
  const [saved, commit] = useState<Message[]>([]);
  const active = useRef<AbortController | null>(null);
  const mounted = useRef(true);
  const draftId = useRef("");
  const log = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const messages = [
    ...(history.data || []),
    ...saved.filter((m) => !history.data?.some((prev) => prev.id === m.id)),
  ];
  const previous = history.data?.at(-2)?.scope;
  const scope = chat ? undefined : (choice === undefined ? previous : choice) ?? undefined;
  const compare = scope?.task === "compare";
  const missing = scope?.ids.some((id) => !docs.some((d) => d.id === id));
  const suggestions = chat
    ? ["你是什么模型？", "帮我拟一份读书计划"]
    : scope ? (compare ? [overviewQuestion] : ["这些文档分别有哪些要求？", "有哪些共同的注意事项？"])
    : overview?.questions.slice(0, 3) ?? ["有哪些需要注意的事项？"];
  const ideas = [...new Set([
    ...(messages.length && !compare ? chat ? ["换一个角度解释一下。", "可以给我举个例子吗？"] :
      ["具体有哪些限制条件？", "还有哪些例外情况？"] : []),
    ...suggestions,
    ...(chat ? ["帮我把这段话改得更简洁。", "把下面的内容整理成行动清单。", "帮我写一封简短的邮件。"]
      : compare ? ["各份文档的适用对象有什么区别？", "对比各份文档中的时间要求。", "不同版本的费用标准有什么差异？"]
      : ["有哪些关键时间节点？", "具体的办理流程是什么？", "有哪些常见问题？"]),
  ])].slice(0, 6);
  function fillQuestion(next: string) {
    if (next !== text) remember({ was: text, now: next });
    setText(next);
    setInspire(false);
    requestAnimationFrame(() => {
      input.current?.focus();
      input.current?.setSelectionRange(next.length, next.length);
    });
  }
  function applyScope(next?: Scope) {
    selectScope(next ?? null);
    if (next?.task === "compare" && !text.trim()) setText(overviewQuestion);
    if (next?.task !== "compare" && text === overviewQuestion) setText("");
    requestAnimationFrame(() => input.current?.focus());
  }
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      active.current?.abort();
    };
  }, []);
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
  function replay(original: Message, edit: boolean) {
    const originalMode = original.mode ?? mode;
    setRetry({
      id: original.id, value: original.content, edit, mode: originalMode, legacy: !original.mode,
      scope: original.mode ? original.scope ?? undefined : scope,
      documentId: originalMode === "chat" ? undefined : original.mode
        ? original.document_id ?? undefined : scope ? undefined : selected?.id,
    });
  }
  async function send(e: FormEvent, repeat?: Replay) {
    e.preventDefault();
    const value = (repeat?.value ?? text).trim();
    if (!value || active.current || (!repeat && missing)) return;
    const ctrl = new AbortController();
    active.current = ctrl;
    const { signal } = ctrl;
    setError("");
    if (repeat) setRetry(undefined);
    else {
      remember(undefined);
      setText("");
    }
    setSending(true);
    ask(value);
    show("");
    const requested = repeat ? repeat.scope : scope;
    report(requested ? requested.task === "compare" ? "正在本机对比文档…" : "正在检索所选文档…" : "正在准备回答…");
    follow.current = true;
    let id = thread || draftId.current;
    try {
      if (!id) {
        id = (await api<Thread>(path, "POST", {}, signal)).id;
        draftId.current = id;
        refresh();
      }
      const target = path + "/" + id + "/messages";
      const generate = () =>
        stream(target, value, signal, (part) => show((previous) => previous + part), generation,
          repeat?.mode ?? mode, repeat ? repeat.documentId : selected?.id, repeat?.id, requested);
      let result;
      try {
        result = await generate();
      } catch (e) {
        if (!(e instanceof ApiError && e.remaining)) throw e;
        report("正在为文档建立索引…");
        await indexBase(base.id, signal, (n) =>
          report(n ? "正在建立索引，剩余 " + n + " 个片段…" : "正在检索文档…"),
        );
        result = await generate();
      }
      commit((previous) => [...previous, result.question, result.answer]);
      if (!thread && !signal.aborted) {
        const current = new URL(window.location.href);
        current.searchParams.set("base", base.id);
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
        history.reload();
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
        }}
      >
        <div className="log-inner">
          {messages.length > 0 && title && title !== messages[0].content && (
            <h2 className="thread-title">{title}</h2>
          )}
          {!messages.length && !question && (
            <div className="intro" key={scope?.task ?? mode}>
              <Mark />
              <h1>{chat ? "今天想聊什么？" : compare ? "想比较哪些内容？" : "想了解什么？"}</h1>
              <p>
                {chat
                  ? "可以讨论想法、写作或翻译。自由聊天不会读取知识库文档。"
                  : scope ? "已选择 " + scope.ids.length + " 份文档。" + (compare
                    ? "直接发送可对比要点，也可以输入想比较的具体指标。" : "我会分别检索，再综合原文回答。")
                  : docs.length
                    ? selected ? `当前只检索「${selected.filename}」，回答附有原文位置和摘录。`
                      : `我会从「${base.name}」的 ${docs.length} 份文档中查找答案，标明原文位置和出处。`
                    : "上传 PDF、Word、TXT、Markdown 或 PNG/JPEG 图片后可以查阅原文，也可以直接切换到自由聊天。"}
              </p>
              {chat || docs.length ? (
                <div className={chat ? "suggestions general" : "suggestions"}>
                  {!chat && !scope && !selected && (
                    <button className="btn" onClick={() => showReader({ id: docs[0].id })}>
                      <BookOpen size={16} />查看全文总结
                    </button>
                  )}
                  {suggestions.map((q) => (
                    <button
                      key={q}
                      className="btn"
                      onClick={() => fillQuestion(q)}
                    >
                      {q}
                    </button>
                  ))}
                </div>
              ) : (
                <Link className="btn primary" href={"/documents?base=" + base.id}>
                  <Upload />
                  上传文档
                </Link>
              )}
            </div>
          )}
          {messages.map((m, i) => {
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
              tools={<MessageTools path={path} message={m} busy={!!question}
                replay={original?.role === "user" ? () => replay(original, m.role === "user") : undefined} />}
            />;
          })}
          {question && (
            <>
              <Bubble role="user" content={question} />
              <Bubble role="assistant" content={answer || status} pending />
            </>
          )}
        </div>
      </div>
      {retry && <ReplayDialog retry={retry} docs={docs} model={model}
        close={() => setRetry(undefined)} submit={send} />}
      {inspire && <Modal title="提问灵感" close={() => setInspire(false)}>
        <div className="prompt-list">
          <p>{chat ? "自由聊天" : compare ? "对比分析" : scope ? "联合问答" : "文档问答"} · 选择后可继续编辑，确认后再发送。</p>
          {ideas.map((idea) => <button key={idea} onClick={() => fillQuestion(idea)}>
            <Lightbulb size={16} /><span>{idea}</span><CornerDownLeft size={15} />
          </button>)}
        </div>
      </Modal>}
      <div className="compose-wrap">
        {away && <button className="to-latest" aria-label="回到最新消息" title="回到最新消息" onClick={() => {
          const el = log.current;
          if (el) el.scrollTo({ top: el.scrollHeight, behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth" });
        }}><ArrowDown size={17} /></button>}
        <Notice error={error} />
        {!chat && (!!docs.length || scope) && <ScopePicker docs={docs} active={scope} selected={selected}
          busy={!!question} cloud={generation !== "local"} change={applyScope} />}
        {missing && <Notice error="所选文档已不可用，请重新选择或退出多文档。" />}
        {!chat && !scope && selected && <button className="scope-label" onClick={() => showReader({ id: selected.id })}>
          <FileText size={14} /><span className="truncate">只问这份文档 · {selected.filename}</span>
        </button>}
        <div className="chat-options">
          <div className="chat-modes" role="group" aria-label="回答模式">
            {([["auto", "文档问答", BookOpen], ["chat", "自由聊天", MessagesSquare]] as const).map(
              ([id, name, Icon]) => (
                <button
                  type="button"
                  key={id}
                  aria-pressed={mode === id}
                  disabled={!!question}
                  onClick={() => {
                    if (id === "chat" && compare && text === overviewQuestion) setText("");
                    setMode(id);
                    input.current?.focus();
                  }}
                >
                  <Icon size={15} aria-hidden="true" />
                  {name}
                </button>
              ),
            )}
          </div>
          <span className="chat-model" aria-label={compare ? "本地对比" : "当前模型 " + model}>
            {compare ? "本地对比" : model}
          </span>
        </div>
        <form className="composer" onSubmit={send}>
          <textarea
            ref={input}
            rows={2}
            maxLength={600}
            placeholder={chat ? "发消息，不读取知识库文档…" : scope ? (compare ? "想对比哪些指标？" : "向所选文档提问…")
              : selected ? "向这份文档提问…" : "向知识库提问…"}
            aria-label={chat ? "自由聊天消息" : "向知识库提问"}
            value={text}
            readOnly={!!question}
            onChange={(e) => { remember(undefined); setText(e.target.value); }}
            onKeyDown={(e) => {
              if (e.altKey && e.key === "/" && !e.nativeEvent.isComposing && !question && (chat || docs.length)) {
                e.preventDefault();
                setInspire(true);
              }
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                e.currentTarget.form?.requestSubmit();
              }
            }}
          />
          <div className="row between">
            <div className="compose-actions">
              {(chat || !!docs.length) && <button className="ideas-trigger" title="提问灵感 (Alt + /)"
                aria-keyshortcuts="Alt+/" type="button" disabled={!!question} onClick={() => setInspire(true)}>
                <Lightbulb size={15} />提问灵感
              </button>}
              {insertion && insertion.now === text && !question && <button type="button" className="undo-fill"
                aria-label="撤销填入" title="撤销填入" onClick={() => {
                  setText(insertion.was);
                  remember(undefined);
                  input.current?.focus();
                }}><Undo2 size={15} /></button>}
              <small className={text.length > 550 ? "near-limit" : ""}>
                {text.length}/600 <span className="wide"> · Enter 发送，Shift + Enter 换行</span>
              </small>
            </div>
            {question ? (
              <button
                key="stop"
                className="send"
                type="button"
                aria-label="停止生成"
                onClick={() => active.current?.abort()}
              >
                <Square size={15} fill="currentColor" />
              </button>
            ) : (
              <button
                key="send"
                className="send"
                aria-label="发送问题"
                disabled={!text.trim() || missing}
              >
                <ArrowUp size={21} />
              </button>
            )}
          </div>
        </form>
        <small>
          {compare ? "仅在本机提取和对比原文，不调用云端模型。" : generation === "local"
            ? chat ? "在本地生成回答，不读取文档。" : "在本地处理，请核对引用原文。"
            : chat
              ? "本条消息和最近两轮连续聊天会发送给 DeepSeek，不读取文档。"
              : "文档问答会将问题、相关追问和检索片段发送给 DeepSeek，请核对引用原文。"}
        </small>
      </div>
    </>
  );
}

function Bubble({
  role,
  content,
  citations = [],
  scope,
  pending = false,
  ungrounded = false,
  docs,
  onCite,
  tools,
  hit,
}: {
  tools?: React.ReactNode;
  hit?: boolean;
  role: string;
  content: string;
  citations?: Source[];
  scope?: Scope | null;
  pending?: boolean;
  ungrounded?: boolean;
  docs?: Doc[];
  onCite?: (source: Source) => void;
}) {
  const grouped = role === "assistant" && !!scope;
  const groups = grouped
    ? scope.ids.map((id) => citations.filter((c) => c.document_id === id)).filter((group) => group.length)
    : citations.map((c) => [c]);
  return (
    <article className={"bubble " + role + (grouped ? " multi-answer" : "") + (pending ? " generating" : "") + (hit ? " search-hit" : "")}>
      {role === "assistant" && (
        <div className="author">
          <Mark />
          DocPilot
          {ungrounded && <small>未引用文档</small>}
        </div>
      )}
      {role === "user" && scope && <small className="past-scope">{scopeName(scope)} · {scopeFiles(scope, docs ?? [])}</small>}
      <div className="answer-text">
        {role === "assistant" && !pending ? <Markdown text={content} /> : content}
        {pending && <i />}
      </div>
      {citations.length > 0 && (
        <div className="sources">
          <small>引用来源 · {grouped ? groups.length + " 份文档 · " + citations.length + " 处原文" : citations.length}</small>
          {groups.map(([first, ...more], i) => {
            const available = docs?.some((d) => d.id === first.document_id);
            return <details key={first.chunk_id + i} onToggle={(e) => {
              if (e.currentTarget.open && available) onCite?.(first);
            }}>
              <summary>
                <FileText size={15} />
                <span className="truncate">{first.filename}</span>
                {more.length ? (more.length + 1) + " 处原文" : "第 " + first.page_number + " " + unitOf(first.filename)}
                <ChevronDown size={15} />
              </summary>
              {[first, ...more].map((c, index) => (
                <div key={c.chunk_id + index}>
                  {!!more.length && <small>第 {c.page_number} {unitOf(c.filename)}</small>}
                  <blockquote>{c.text}</blockquote>
                  {available && <button className="textbtn source-jump" onClick={() => onCite?.(c)}>
                    <BookOpen size={15} />{isPdf(c.filename) ? "在 PDF 中打开" : isImage(c.filename) ? "对照原图" : "查看原文段落"}
                  </button>}
                </div>
              ))}
              {!available && <small>原文档已不可用，以上为历史摘录。</small>}
            </details>;
          })}
        </div>
      )}
      {tools}
    </article>
  );
}
