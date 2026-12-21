import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  AlertCircle,
  ChevronDown,
  LoaderCircle,
  X,
  FolderOpen,
  FileText,
  FileImage,
  FileType2,
  NotebookText,
  MessagesSquare,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { isImage, isPdf, problem, type Base, type Doc } from "../lib/api";
export function Mark() {
  return (
    <svg width="36" height="36" viewBox="0 0 40 40" aria-hidden="true">
      <path d="M2 12 38 3 14 23Z" fill="#19ac96" />
      <path d="M14 23 38 3 17 36Z" fill="#085e56" />
      <path d="M18 24 38 3 29 34Z" fill="#10877a" />
    </svg>
  );
}
export function Brand() {
  return (
    <span className="brand">
      <Mark />
      DocPilot
    </span>
  );
}
export function Busy({ label = "正在加载…" }: { label?: string }) {
  return (
    <div className="busy" role="status">
      <LoaderCircle className="spin" size={18} />
      {label}
    </div>
  );
}
export function Notice({ error, retry }: { error?: string; retry?: () => void }) {
  return error ? (
    <div className="notice" role="alert">
      <AlertCircle size={17} />
      <span>{error}</span>
      {retry && (
        <button className="textbtn" onClick={retry} type="button">
          重试
        </button>
      )}
    </div>
  ) : null;
}
export function Empty({
  icon: Icon = FolderOpen,
  title,
  children,
}: {
  icon?: LucideIcon;
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty">
      <span className="symbol">
        <Icon size={25} />
      </span>
      <h3>{title}</h3>
      {children}
    </div>
  );
}
export function NoBase() {
  return (
    <Empty title="还没有知识库">
      <p>创建一个知识库，开始整理文档和对话。</p>
      <Link className="btn primary" href="/library?new=1">
        新建知识库
      </Link>
    </Empty>
  );
}
export function Modal({
  title,
  close,
  children,
  locked = false,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
  locked?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current!;
    el.showModal();
    return () => el.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault();
        if (!locked) close();
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget && !locked) close();
      }}
    >
      <div className="dialog-body">
        <div className="row between">
          <h2>{title}</h2>
          <button className="icon" aria-label="关闭" disabled={locked} onClick={close}>
            <X />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  );
}
export function Confirm({
  title,
  description,
  close,
  remove,
}: {
  title: string;
  description: string;
  close: () => void;
  remove: () => Promise<void>;
}) {
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  return (
    <Modal title={title} close={close} locked={busy}>
      <p className="description">{description}</p>
      <Notice error={error} />
      <div className="actions">
        <button className="btn" disabled={busy} onClick={close}>
          取消
        </button>
        <button
          className="btn danger"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            try {
              await remove();
              close();
            } catch (e) {
              setError(problem(e));
              setBusy(false);
            }
          }}
        >
          {busy ? "正在删除…" : "确认删除"}
        </button>
      </div>
    </Modal>
  );
}
export function BaseSelect({
  list,
  id,
  change,
}: {
  list: Base[];
  id: string;
  change: (id: string) => void;
}) {
  return (
    <label className="selector">
      <FolderOpen size={18} />
      <select value={id} aria-label="选择知识库" onChange={(e) => change(e.target.value)}>
        {list.map((b) => (
          <option value={b.id} key={b.id}>
            {b.name}
          </option>
        ))}
      </select>
      <ChevronDown size={16} />
    </label>
  );
}
export function Status({ status, task }: { status: Doc["status"]; task?: Doc["task"] }) {
  if (task === "cancelled") return <span className="status cancelled">已取消</span>;
  if (task === "retry_wait") return <span className="status processing">等待重试</span>;
  if (task === "queued") return <span className="status processing">已排队</span>;
  if (task === "indexing") return <span className="status processing">索引中</span>;
  if (task === "failed") return <span className="status failed">处理失败</span>;
  return (
    <span className={"status " + status}>
      {{ ready: "已就绪", processing: "解析中", failed: "解析失败" }[status]}
    </span>
  );
}
export function MiniIcon({ chat = false, name = "" }: { chat?: boolean; name?: string }) {
  const [Icon, color] = chat ? [MessagesSquare, "chat-icon"] as const
    : isImage(name) ? [FileImage, "image-icon"] as const
    : isPdf(name) ? [FileText, "file-icon"] as const
    : name.toLowerCase().endsWith(".docx") ? [FileType2, "word-icon"] as const
    : [NotebookText, "text-icon"] as const;
  return (
    <span className={"mini " + color} aria-hidden="true">
      <Icon size={19} />
    </span>
  );
}
