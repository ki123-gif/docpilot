import { CheckCircle2, CircleAlert, Clock3, LoaderCircle, Search, X } from "lucide-react";
import { isImage, type Doc } from "../lib/api";

export type QueueItem = {
  name: string;
  state: "waiting" | "processing" | "ready" | "failed" | "skipped";
  reason?: string;
};

const status = {
  waiting: ["等待中", Clock3], processing: ["上传中", LoaderCircle], ready: ["已上传", CheckCircle2],
  failed: ["失败", CircleAlert], skipped: ["已跳过", Clock3],
} as const;

export function Queue({ items, stop, dismiss, stopping }: {
  items: QueueItem[]; stop: () => void; dismiss: () => void; stopping: boolean;
}) {
  const total = items.length;
  const waiting = items.filter((item) => item.state === "waiting").length;
  const running = items.some((item) => item.state === "processing");
  const finished = total - waiting - Number(running);
  const success = items.filter((item) => item.state === "ready").length;
  const failed = items.filter((item) => item.state === "failed").length;
  return (
    <section className="file-queue panel" aria-label="上传队列">
      <div className="row between">
        <strong role="status">
          {running ? "正在处理 " + (finished + 1) + " / " + total : "已上传 " + success + " / " + total}
          {!!failed && " · " + failed + " 份失败"}
        </strong>
        {running ? <button className="textbtn" disabled={!waiting || stopping} onClick={stop}>
          {stopping ? "当前文件完成后停止" : waiting ? "停止后续上传" : "最后一份"}
        </button> : <button className="icon" aria-label="收起上传队列" onClick={dismiss}><X /></button>}
      </div>
      {running && <p>请保持页面打开，等待文件传输完成。</p>}
      <progress value={finished} max={total} aria-label="已处理文件数" />
      <ul>
        {items.map(({ name, state, reason }, i) => {
          const [label, Icon] = status[state];
          return <li key={i} data-state={state}>
            <Icon size={16} className={state === "processing" ? "spin" : ""} />
            <span className="truncate" title={name}>{name}</span><small>{label}</small>
            {reason && <p>{reason}</p>}
          </li>;
        })}
      </ul>
    </section>
  );
}

export function checkFile(file: File) {
  if (!file.size) return "文件为空，请选择有内容的文档。";
  if (/\.doc$/i.test(file.name)) return "请将旧版 Word 文档另存为 .docx 后上传。";
  if (!isImage(file.name) && !/\.(pdf|docx|txt|md|markdown)$/i.test(file.name))
    return "请选择 PDF、DOCX、TXT、Markdown 或 PNG/JPEG 图片。";
  if (file.size > 10485760) return "文件大小不能超过 10 MB。";
}

export const initialFilters = { text: "", format: "", sort: "latest" };
type Filters = typeof initialFilters;
function formatOf(name: string) {
  if (isImage(name)) return "image";
  const extension = name.split(".").at(-1)?.toLowerCase();
  return extension === "markdown" ? "md" : extension;
}
const byName = new Intl.Collator("zh-CN", { numeric: true });
export function filterFiles(docs: Doc[], filters: Filters) {
  const query = filters.text.trim().toLowerCase();
  const rows = docs.filter((d) =>
    (!filters.format || filters.format === formatOf(d.filename)) && d.filename.toLowerCase().includes(query));
  if (filters.sort === "name") rows.sort((a, b) => byName.compare(a.filename, b.filename));
  if (filters.sort === "size") rows.sort((a, b) => b.size_bytes - a.size_bytes);
  return rows;
}
export function FileFilters({ value, change }: { value: Filters; change: (next: Filters) => void }) {
  return (
    <div className="file-filters">
      <label><Search size={16} /><input aria-label="搜索文档" placeholder="搜索文档名称" type="search"
        value={value.text} onChange={(e) => change({ ...value, text: e.target.value })} /></label>
      <select aria-label="文档格式" value={value.format} onChange={(e) => change({ ...value, format: e.target.value })}>
        <option value="">全部格式</option><option value="pdf">PDF</option><option value="docx">Word</option>
        <option value="txt">TXT</option><option value="md">Markdown</option><option value="image">图片</option>
      </select>
      <select aria-label="文档排序" value={value.sort} onChange={(e) => change({ ...value, sort: e.target.value })}>
        <option value="latest">最近上传</option><option value="name">按文件名</option><option value="size">从大到小</option>
      </select>
    </div>
  );
}
