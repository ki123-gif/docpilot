import { useEffect, useState, type FormEvent } from "react";
import { Bookmark, Check, Copy, Pencil, RefreshCw, ThumbsDown, ThumbsUp } from "lucide-react";
import { api, problem, scopeName, scopeFiles, type Scope, type ChatMode, type Doc, type Message } from "../lib/api";
import { Modal, Notice } from "../ui/common";

export function MessageTools({ path, message, replay, busy }: {
  path: string;
  message: Message;
  replay?: () => void;
  busy: boolean;
}) {
  const [bookmark, setBookmark] = useState(message.bookmark_id);
  const [feedback, rate] = useState(message.feedback);
  const [saving, save] = useState(false);
  const [copied, mark] = useState(false);
  const [error, setError] = useState("");
  const user = message.role === "user";
  const copyLabel = user ? "复制问题" : "复制回答";
  const again = user ? "编辑并重发" : "重新生成";
  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => mark(false), 1800);
    return () => clearTimeout(timer);
  }, [copied]);
  async function copy() {
    setError("");
    try {
      await navigator.clipboard.writeText(message.content);
      mark(true);
    } catch {
      setError("无法写入剪贴板，请选中文字后手动复制。");
    }
  }
  async function toggleBookmark() {
    save(true);
    setError("");
    try {
      if (bookmark) {
        await api("/notebook/" + bookmark, "DELETE");
        setBookmark(null);
      } else {
        const saved = await api<{ id: string }>("/notebook", "POST", { message_id: message.id });
        setBookmark(saved.id);
      }
    } catch (err) {
      setError(problem(err));
    } finally {
      save(false);
    }
  }
  async function vote(value: Message["feedback"]) {
    save(true);
    setError("");
    try {
      const updated = await api<Message>(
        path + "/" + message.conversation_id + "/messages/" + message.id + "/feedback",
        "PATCH", { feedback: feedback === value ? null : value },
      );
      rate(updated.feedback);
    } catch (err) {
      setError(problem(err));
    } finally {
      save(false);
    }
  }
  return (
    <>
      <div className="message-tools">
        <button title={copyLabel} aria-label={copyLabel} onClick={copy}>
          {copied ? <Check /> : <Copy />}
        </button>
        {replay && <button disabled={busy} title={again} aria-label={again} onClick={replay}>
          {user ? <Pencil /> : <RefreshCw />}
        </button>}
        {!user && <button aria-label={bookmark ? "取消收藏" : "收藏回答"}
          title={bookmark ? "取消收藏" : "收藏回答"} aria-pressed={!!bookmark}
          disabled={busy || saving} onClick={toggleBookmark}>
          <Bookmark fill={bookmark ? "currentColor" : "none"} />
        </button>}
        {!user && ([["helpful", "有帮助", ThumbsUp], ["unhelpful", "没帮助", ThumbsDown]] as const)
          .map(([value, label, Icon]) => (
            <button key={value} title={label} aria-label={label} disabled={saving || busy}
              aria-pressed={feedback === value} onClick={() => vote(value)}>
              <Icon />
            </button>
          ))}
        <small role="status">{copied ? "已复制" : ""}</small>
      </div>
      <Notice error={error} />
    </>
  );
}

export type Replay = {
  id: string;
  value: string;
  edit: boolean;
  mode: ChatMode;
  documentId?: string;
  scope?: Scope;
  legacy: boolean;
};

export function ReplayDialog({ retry, docs, model, close, submit }: {
  retry: Replay;
  docs: Doc[];
  model: string;
  close: () => void;
  submit: (event: FormEvent, retry: Replay) => void;
}) {
  const [value, setValue] = useState(retry.value);
  const selected = docs.find((d) => d.id === retry.documentId);
  const missing = (!!retry.documentId && !selected) || retry.scope?.ids.some((id) => !docs.some((doc) => doc.id === id));
  const compare = retry.scope?.task === "compare";
  const chat = retry.mode === "chat";
  return (
    <Modal title={retry.edit ? "编辑并重发" : "重新生成回答"} close={close}>
      <form className="replay-form" onSubmit={(e) => {
        e.preventDefault();
        if (!missing && value.trim()) submit(e, { ...retry, value });
      }}>
        <label className="field">{retry.edit ? "修改问题" : "原问题"}
          <textarea value={value} onChange={(e) => setValue(e.target.value)} rows={4}
            readOnly={!retry.edit} autoFocus={retry.edit} maxLength={600} required />
        </label>
        <p className="replay-scope">
          {retry.scope ? scopeName(retry.scope) + " · " + scopeFiles(retry.scope, docs) :
            chat ? "自由聊天 · 不读取文档" : "文档问答 · " + (missing ? "原文档不可用" : selected?.filename ?? "整个知识库")}
          {" · " + (compare ? "本地对比" : model)}
        </p>
        {retry.legacy && <p>旧消息未记录模式和文档范围，本次沿用当前选择。</p>}
        <p>使用原问题之前的上下文，新问答会追加到对话末尾，原记录保留。</p>
        {!compare && model !== "本地模型" && <p>{chat ? "问题和相关聊天记录" : "问题、相关追问和检索片段"}可能发送给 DeepSeek，调用按量计费。</p>}
        {missing && <Notice error="原文档已删除或尚未就绪，无法按原范围重发。" />}
        <div className="actions">
          <button className="btn" type="button" onClick={close}>取消</button>
          <button className="btn primary" disabled={missing || !value.trim()}>
            {retry.edit ? "确认重发" : "确认生成"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
