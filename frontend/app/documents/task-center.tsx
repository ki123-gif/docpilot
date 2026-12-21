import { memo, useState } from "react";
import { CheckCircle2, ChevronDown, Clock3, CircleAlert, CirclePause, Layers3, LoaderCircle, RotateCw, X } from "lucide-react";
import { api, kb, problem, isImage, type Doc } from "../lib/api";
import { Notice } from "../ui/common";

export function taskText(doc: Doc) {
  switch (doc.task) {
    case "queued": return "等待处理";
    case "parsing": return isImage(doc.filename) ? "正在识别图片文字" : "正在提取文字";
    case "indexing": return "正在建立索引";
    case "retry_wait": return "等待自动重试 · 第 " + doc.retry_count + " 次";
    case "cancelled": return "已取消";
    case "completed": return "索引已完成";
    default: return doc.status === "failed" ? (doc.chunk_count ? "索引失败" : "解析失败") : "正在解析";
  }
}

export function failureText(doc: Doc) {
  const message = doc.error_message ?? "";
  if (doc.task === "cancelled") return "处理已取消，原件仍保留。可在任务中心恢复。";
  if (message.includes("20 scanned pages")) return "每份 PDF 最多识别 20 个扫描页，请拆分后上传。";
  if (message.includes("OCR image dimensions")) return "请上传单帧图片，最多 2400 万像素，长边不超过 16000 像素。";
  if (message.includes("OCR unavailable")) return "本地 OCR 服务暂不可用，请在服务恢复后重试。";
  if (message.includes("OCR timed out")) return "文字识别超时，请拆分扫描件或缩小图片后重试。";
  if (message.includes("OCR found no")) return "未识别出文字，请上传清晰、正向的中英文扫描件。";
  if (message.includes("OCR")) return "无法识别图片，请检查文件是否完整、格式是否正确。";
  if (message.includes("assword") || message.includes("encrypted")) return "请先解除文档加密，再重新上传。";
  if (message.includes("300")) return "PDF 超过 300 页，请拆分后上传。";
  if (message.includes("text limit") || message.includes("too large")) return "文字或文件内容超限，请拆分后重新上传。";
  if (message.includes("timed out")) return "解析超时，请尝试拆分文档。";
  if (message.includes("interrupted")) return "后台处理被中断，请重试。";
  if (message.includes("Original") || message.includes("Stored file")) return "无法读取原件，请检查存储或重新上传。";
  if (doc.chunk_count) return "索引未完成，已保存的片段可继续处理。";
  return "无法提取文字，请检查文件是否为空、损坏或不含文字。";
}

const TaskRow = memo(function TaskRow({ doc, reload }: { doc: Doc; reload: () => void }) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const cancelled = doc.task === "cancelled";
  const running = doc.status === "processing";
  const label = running ? "取消处理" : cancelled ? "恢复处理" : "重试";
  const Icon = doc.status === "ready" ? CheckCircle2 : cancelled ? CirclePause :
    !running ? CircleAlert : doc.task === "queued" || doc.task === "retry_wait" ? Clock3 : LoaderCircle;
  async function change() {
    setPending(true);
    setError("");
    try {
      await api(kb(doc.knowledge_base_id) + "/documents/" + doc.id +
        "/task?action=" + (running ? "cancel" : "retry"), "POST");
    } catch (err) {
      setError(problem(err));
    } finally {
      reload();
      setPending(false);
    }
  }
  return <li data-state={doc.task ?? doc.status}>
    <Icon size={17} className={Icon === LoaderCircle ? "spin" : ""} />
    <div>
      <strong className="truncate" title={doc.filename}>{doc.filename}</strong>
      <div className="task-info">
        <span>{taskText(doc)}</span>
        {!!doc.chunk_count && <small>{doc.indexed_chunks} / {doc.chunk_count} 个片段</small>}
      </div>
      {running && !!doc.chunk_count && <progress aria-label={doc.filename + " 索引进度"}
        value={doc.indexed_chunks} max={doc.chunk_count} />}
      {doc.status === "failed" && !cancelled && <p>{failureText(doc)}</p>}
      <Notice error={error} />
    </div>
    {doc.status !== "ready" && <button className="textbtn" disabled={pending} onClick={change}
      aria-label={label + " " + doc.filename}>
      {running ? <X size={14} /> : <RotateCw size={14} />}{label}
    </button>}
  </li>;
});

export function TaskCenter({ docs, reload }: { docs: Doc[]; reload: () => void }) {
  const [expanded, expand] = useState<boolean>();
  const [filter, select] = useState<"all" | "pending">("all");
  const tasks = docs.filter((doc) => doc.task || doc.status === "failed");
  const running = tasks.filter((doc) => doc.status === "processing");
  const stopped = tasks.filter((doc) => doc.status === "failed");
  const completed = tasks.filter((doc) => doc.status === "ready");
  const open = expanded ?? !!(running.length || stopped.length);
  const summary = [
    running.length && running.length + " 份处理中",
    stopped.length && stopped.length + " 份已取消或失败",
    completed.length && completed.length + " 份已完成",
  ].filter(Boolean).join(" · ");
  const rows = [...running, ...stopped, ...(filter === "all" ? completed : [])];
  return (
    <section className="panel task-center" aria-label="后台任务">
      <button className="task-toggle" aria-expanded={open} onClick={() => expand(!open)}>
        <Layers3 size={19} />
        <strong>任务中心</strong>
        <span role="status">{summary || "上传后自动解析并建立索引"}</span>
        <ChevronDown size={17} />
      </button>
      {open && <>
        <div className="task-tools">
          <small>上传完成后可关闭页面，后台会继续处理。</small>
          {!!tasks.length && <button className="textbtn" aria-pressed={filter === "pending"}
            onClick={() => select(filter === "all" ? "pending" : "all")}>
            {filter === "all" ? "只看未完成" : "显示全部"}
          </button>}
        </div>
        <ul>{rows.map((doc) => <TaskRow key={doc.id} doc={doc} reload={reload} />)}</ul>
        {!rows.length && <p role="status">{tasks.length ? "所有任务已完成。" : "暂无后台任务。此前上传的文档仍可在下方查看。"}</p>}
      </>}
    </section>
  );
}
