"use client";
import { TaskCenter, failureText, taskText } from "./task-center";
import { useEffect, useEffectEvent, useRef, useState } from "react";
import Link from "next/link";
import { Queue, checkFile, type QueueItem, FileFilters, initialFilters, filterFiles } from "./upload-tools";
import { useRouter, useSearchParams } from "next/navigation";
import {
  FileText,
  CloudUpload,
  Trash2,
  MessagesSquare,
  ArrowRight,
  LoaderCircle,
  Check,
} from "lucide-react";
import { useSession, Protected } from "../ui/workspace";
import { BaseSelect, Busy, Notice, Empty, NoBase, Modal, Confirm, Status, MiniIcon } from "../ui/common";
import { api, kb, problem, unitOf, isPdf, dateOf, sizeOf, indexBase, useData, type Doc, type Chunk, type Digest } from "../lib/api";

export default function Page() {
  return (
    <Protected>
      <Documents />
    </Protected>
  );
}
function Documents() {
  const {
    libraries: { data, error, reload },
  } = useSession();
  const router = useRouter(),
    params = useSearchParams();
  const base = data?.find((b) => b.id === params.get("base")) || data?.[0];
  return (
    <>
      <header className="heading">
        <h1>文档管理</h1>
        {base && data && (
          <BaseSelect list={data} id={base.id} change={(id) => router.push("/documents?base=" + id)} />
        )}
      </header>
      {error ? (
        <Notice error={error} retry={reload} />
      ) : !data ? (
        <Busy />
      ) : !base ? (
        <NoBase />
      ) : (
        <Files key={base.id} id={base.id} selected={params.get("doc")} />
      )}
    </>
  );
}
function Files({ id, selected }: { id: string; selected: string | null }) {
  const router = useRouter();
  const path = kb(id) + "/documents";
  const link = "/documents?base=" + id;
  const docs = useData<Doc[]>(path, true);
  const [removing, remove] = useState<Doc>(),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(""),
    [drag, setDrag] = useState(false),
    [success, done] = useState("");
  const input = useRef<HTMLInputElement>(null),
    request = useRef<AbortController | null>(null);
  const [queue, setQueue] = useState<QueueItem[]>([]);
  const [stopping, setStopping] = useState(false);
  const stop = useRef(false);
  const [filters, changeFilters] = useState(initialFilters);
  const visible = filterFiles(docs.data ?? [], filters);
  const [uploaded, setUploaded] = useState("");
  const [filename, setFilename] = useState("");
  const latest = docs.data?.find((d) => d.id === uploaded);
  const digest = useData<Digest>(latest?.status === "ready" ? path + "/" + uploaded + "/overview" : null);
  const current = docs.data?.find((d) => d.id === selected);
  const processing = docs.data?.some((d) => d.status === "processing");
  useEffect(() => () => request.current?.abort(), []);
  const refreshTasks = useEffectEvent(() => {
    if (!docs.loading) docs.reload();
  });
  useEffect(() => {
    const refresh = () => refreshTasks();
    const timer = processing ? setInterval(refresh, 1500) : undefined;
    window.addEventListener("focus", refresh);
    return () => {
      clearInterval(timer);
      window.removeEventListener("focus", refresh);
    };
  }, [processing]);
  async function upload(files: File[]) {
    if (!files.length || busy) return;
    const batch = files.length > 1;
    const entries: QueueItem[] = files.map(({ name }) => ({ name, state: "waiting" }));
    function report(i: number, state: QueueItem["state"], reason?: string) {
      entries[i] = { name: files[i].name, state, reason };
      if (batch) setQueue([...entries]);
    }
    setError("");
    done("");
    setQueue([]);
    setUploaded("");
    setStopping(false);
    stop.current = false;
    const ctrl = new AbortController();
    request.current = ctrl;
    try {
      for (const [i, file] of files.entries()) {
        if (ctrl.signal.aborted) return;
        if (stop.current) {
          setQueue(entries.map((item) => item.state === "waiting" ? { ...item, state: "skipped" } : item));
          break;
        }
        const reason = checkFile(file);
        if (reason) {
          if (!batch) setError(reason);
          report(i, "failed", reason);
          continue;
        }
        setBusy("正在上传 " + file.name);
        report(i, "processing");
        try {
          const body = new FormData();
          body.set("file", file);
          const saved = await api<Doc>(path + "?background=true", "POST", body, ctrl.signal);
          report(i, "ready");
          if (!batch) {
            setUploaded(saved.id);
            setFilename(saved.filename);
          }
        } catch (e) {
          if (ctrl.signal.aborted) return;
          if (!batch) setError(problem(e));
          report(i, "failed", problem(e));
        }
      }
    } finally {
      if (!ctrl.signal.aborted) {
        setBusy("");
        if (entries.some((entry) => entry.state === "ready")) changeFilters(initialFilters);
        docs.reload();
      }
    }
  }
  async function index() {
    const ctrl = new AbortController();
    request.current = ctrl;
    setBusy("正在建立向量索引…");
    setError("");
    done("");
    try {
      await indexBase(id, ctrl.signal, (n) => setBusy("正在建立索引，剩余 " + n + " 个片段…"));
      done("当前知识库已完成索引。");
    } catch (e) {
      if (!ctrl.signal.aborted) setError(problem(e));
    } finally {
      setBusy("");
    }
  }
  return (
    <>
      <input
        ref={input}
        type="file"
        multiple
        disabled={!!busy}
        aria-label="选择文档"
        accept=".pdf,.docx,.txt,.md,.markdown,.png,.jpg,.jpeg"
        hidden
        onChange={(e) => {
          void upload(Array.from(e.target.files ?? []));
          e.target.value = "";
        }}
      />
      <button
        disabled={!!busy}
        onClick={() => input.current?.click()}
        className={"drop " + (drag ? "drag" : "")}
        onDragOver={(e) => {
          e.preventDefault();
          setDrag(true);
        }}
        onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDrag(false); }}
        onDrop={(e) => {
          e.preventDefault();
          setDrag(false);
          void upload(Array.from(e.dataTransfer.files));
        }}
      >
        {busy ? (
          <>
            <LoaderCircle className="spin" />
            <strong>{busy}</strong>
          </>
        ) : (
          <>
            <CloudUpload size={32} />
            <strong>{drag ? "松开即可上传" : "点击选择或拖入多份文档"}</strong>
            <small>PDF、Word（.docx）、TXT、Markdown、PNG、JPEG · 每份最多 10 MB<br />PDF 最多 300 页，其中最多 20 页可做本地 OCR</small>
          </>
        )}
      </button>
      {!!queue.length && <Queue items={queue} stopping={stopping} dismiss={() => setQueue([])}
        stop={() => { stop.current = true; setStopping(true); }} />}
      <Notice error={error} />
      {success && (
        <div className="success feedback" role="status">
          <Check size={16} />
          {success}
        </div>
      )}
      {docs.data && <TaskCenter docs={docs.data} reload={docs.reload} />}
      {latest?.task === "completed" && (
        <div className="success feedback" role="status"><Check size={16} />解析和索引已完成，可以提问了。</div>
      )}
      {latest?.status === "ready" && (
        <section className="upload-digest">
          {digest.error ? <Notice error={digest.error} retry={digest.reload} /> : digest.data ? (
            <>
              <strong>全文要点 · 已在本机分析 {digest.data.readable_pages} {unitOf(filename)}文字</strong>
              <p>{digest.data.overview}</p>
              <Link className="textbtn" href={"/chat?base=" + id + "&doc=" + uploaded}>
                阅读原文、总结和推荐问题 <ArrowRight size={15} />
              </Link>
            </>
          ) : <Busy label="正在提取全文要点…" />}
        </section>
      )}
      <section className="panel documents">
        <header>
          <h2>{filters.text || filters.format ? "已筛选 " + visible.length : "全部文档 " + (docs.data?.length ?? "")}</h2>
          {!!docs.data?.some((d) => d.status === "ready") && (
            <div className="row">
              <button className="textbtn" disabled={!!busy || processing} title={processing ? "等待后台任务完成" : "检查并补齐索引"} onClick={index}>
                更新索引
              </button>
              <Link href={"/chat?base=" + id}>
                <MessagesSquare />
                去提问
              </Link>
            </div>
          )}
        </header>
        {!!docs.data?.length && <FileFilters value={filters} change={changeFilters} />}
        {docs.error ? (
          <Notice error={docs.error} retry={docs.reload} />
        ) : !docs.data ? (
          <Busy />
        ) : !docs.data.length ? (
          <Empty icon={FileText} title="还没有文档">
            <p>上传后可在这里查看解析状态和原文片段。</p>
          </Empty>
        ) : !visible.length ? (
          <Empty icon={FileText} title="没有匹配的文档">
            <button className="textbtn" onClick={() => changeFilters(initialFilters)}>清空筛选</button>
          </Empty>
        ) : (
          visible.map((d) => (
            <div key={d.id} className="list-item">
              <MiniIcon />
              <Link className="truncate" href={link + "&doc=" + d.id}>
                <strong>{d.filename}</strong>
                <small>
                  {sizeOf(d.size_bytes)} · {d.status !== "ready" ? taskText(d) : isPdf(d.filename)
                    ? d.page_count + " 页 · " + d.chunk_count + " 个片段" : d.page_count + " 段文字"}
                  {!!d.ocr_pages?.length && (isPdf(d.filename) ? " · OCR " + d.ocr_pages.length + " 页" : " · 本地 OCR")}
                </small>
              </Link>
              <small className="wide">{dateOf(d.created_at)}</small>
              <Status status={d.status} task={d.task} />
              {d.status === "ready" && (
                <Link className="textbtn wide" href={"/chat?base=" + id + "&doc=" + d.id}>
                  阅读与总结
                </Link>
              )}
              <button
                className="icon delete"
                aria-label={"删除 " + d.filename}
                onClick={() => remove(d)}
                disabled={!!busy}
              >
                <Trash2 />
              </button>
            </div>
          ))
        )}
      </section>
      {current && (
        <Preview
          key={current.id}
          doc={current}
          path={path + "/" + current.id}
          close={() => router.replace(link, { scroll: false })}
        />
      )}
      {selected && docs.data && !current && <Notice error="未找到该文档。" />}
      {removing && (
        <Confirm
          title="删除文档？"
          description={`将删除「${removing.filename}」及其索引，历史对话和笔记仍会保留已摘录的原文。`}
          close={() => remove(undefined)}
          remove={async () => {
            await api(path + "/" + removing.id, "DELETE");
            done("");
            if (uploaded === removing.id) setUploaded("");
            setError("");
            docs.reload();
          }}
        />
      )}
    </>
  );
}
function Preview({ doc, path, close }: { doc: Doc; path: string; close: () => void }) {
  const [offset, change] = useState(0);
  const page = useData<Chunk[]>(
    doc.status === "ready" ? path + "/chunks?limit=10&offset=" + offset : null,
  );
  return (
    <Modal title="文档详情" close={close}>
      <h3 className="break-words">{doc.filename}</h3>
      <p className="meta">
        {isPdf(doc.filename) ? doc.page_count + " 页 · " + doc.chunk_count + " 个片段" : doc.page_count + " 段文字"} · {sizeOf(doc.size_bytes)}
      </p>
      {!!doc.ocr_pages?.length && <p className="meta">本地 OCR{isPdf(doc.filename) &&
        " · 第 " + doc.ocr_pages.join("、") + " 页"} · 数字和专有名词请核对原件</p>}
      {doc.status === "failed" ? (
        <Notice error={failureText(doc)} />
      ) : doc.status === "processing" ? (
        <Busy label={taskText(doc) + (doc.chunk_count ? " · " + doc.indexed_chunks + " / " + doc.chunk_count : "")} />
      ) : page.error ? (
        <Notice error={page.error} retry={page.reload} />
      ) : !page.data ? (
        <Busy />
      ) : (
        <div className="chunks">
          {page.data.map((c) => (
            <div key={c.id}>
              <small>
                第 {c.page_number} {unitOf(doc.filename)}{isPdf(doc.filename) && " · 片段 " + (c.chunk_index + 1)}
              </small>
              <p>{c.content}</p>
            </div>
          ))}
        </div>
      )}
      {doc.status === "ready" && doc.chunk_count > 10 && (
        <div className="row between">
          <button className="textbtn" disabled={!offset} onClick={() => change(offset - 10)}>
            上一组
          </button>
          <button
            className="textbtn"
            disabled={offset + 10 >= doc.chunk_count}
            onClick={() => change(offset + 10)}
          >
            下一组
          </button>
        </div>
      )}
      {doc.status === "ready" && (
        <div className="actions">
          <Link className="btn" href={"/chat?base=" + doc.knowledge_base_id + "&doc=" + doc.id}>
            阅读与总结
          </Link>
          <Link className="btn primary" href={"/chat?base=" + doc.knowledge_base_id}>
            向知识库提问
            <ArrowRight />
          </Link>
        </div>
      )}
    </Modal>
  );
}
