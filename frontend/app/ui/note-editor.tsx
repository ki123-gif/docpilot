import { useState, type FormEvent } from "react";
import { api, problem, unitOf, type Entry } from "../lib/api";
import { BaseSelect, Modal, Notice } from "./common";
import { useSession } from "./workspace";

export type Excerpt = { document_id: string; filename: string; page: number; quote: string };

export function NoteEditor({ baseId, source, item, close, saved }: {
  baseId: string;
  source?: Excerpt;
  item?: Entry;
  close: () => void;
  saved: () => void;
}) {
  const [base, setBase] = useState(baseId);
  const [body, setBody] = useState(item?.body ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const libraries = useSession().libraries.data ?? [];
  const filename = item?.filename ?? source?.filename;
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (saving || !body.trim()) return;
    setSaving(true);
    setError("");
    try {
      if (item) await api("/notebook/" + item.id, "PATCH", { body, version: item.version });
      else await api("/notebook", "POST", {
        knowledge_base_id: base, body,
        source: source && { document_id: source.document_id, quote: source.quote, page: source.page },
      });
      saved();
    } catch (err) {
      setError(problem(err));
      setSaving(false);
    }
  }
  return (
    <Modal title={item ? "编辑笔记" : "新建笔记"} locked={saving} close={close}>
      <form className="note-editor" onSubmit={submit}>
        {!item && !source ? <BaseSelect list={libraries} id={base} change={setBase} /> :
          <small className="truncate">{libraries.find((b) => b.id === base)?.name}</small>}
        {filename && <blockquote>
          <small>{filename} · 第 {item?.page ?? source?.page} {unitOf(filename)}</small>
          <p>{item?.quote ?? source?.quote}</p>
        </blockquote>}
        <label className="field">笔记内容<small>{body.length}/5000</small>
          <textarea aria-label="笔记内容" autoFocus rows={6} required maxLength={5000} value={body}
            placeholder="记下你的想法、结论或待办…" onChange={(e) => setBody(e.target.value)} />
        </label>
        <Notice error={error} />
        <div className="actions">
          <button type="button" className="btn" disabled={saving} onClick={close}>取消</button>
          <button className="btn primary" disabled={saving || !base || !body.trim()}>
            {saving ? "正在保存…" : "保存笔记"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
