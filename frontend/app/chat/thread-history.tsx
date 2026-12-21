import { memo, useEffect, useState } from "react";
import { Ellipsis, MessageSquare, Pencil, Pin, PinOff, Search, Trash2, X } from "lucide-react";
import { api, problem, useData, type Thread } from "../lib/api";
import { Busy, Confirm, Modal, Notice } from "../ui/common";

export const ThreadHistory = memo(function ThreadHistory({ path, threads, active, open }: {
  path: string;
  threads: ReturnType<typeof useData<Thread[]>>;
  active: string;
  open: (id?: string, term?: string) => void;
}) {
  const [filter, setFilter] = useState("");
  const [term, setTerm] = useState("");
  const [menu, setMenu] = useState("");
  const [rename, edit] = useState<Thread>();
  const [deleting, remove] = useState<Thread>();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const query = filter.trim();
  useEffect(() => {
    const timer = setTimeout(() => setTerm(query), 220);
    return () => clearTimeout(timer);
  }, [query]);
  const results = useData<Thread[]>(term ? path + "?q=" + encodeURIComponent(term) : null, true);
  const current = term ? results : threads;
  function refresh() {
    threads.reload();
    results.reload();
    setMenu("");
  }
  async function patch(item: Thread, body: { title?: string; pinned?: boolean }) {
    setSaving(true);
    setError("");
    try {
      await api(path + "/" + item.id, "PATCH", body);
      edit(undefined);
      refresh();
    } catch (e) {
      setError(problem(e));
    } finally {
      setSaving(false);
    }
  }
  function closeRename() {
    edit(undefined);
    setError("");
  }
  return (
    <div className="thread-browser" onKeyDown={(e) => {
      if (e.key === "Escape" && menu) {
        e.preventDefault();
        setMenu("");
      }
    }}>
      <div className="thread-filter">
        <Search size={15} aria-hidden="true" />
        <input type="search" aria-label="搜索对话" maxLength={100} placeholder="搜索标题或消息"
          value={filter} onChange={(e) => { setFilter(e.target.value); setMenu(""); }} />
        {filter && <button aria-label="清空对话搜索" onClick={() => setFilter("")}><X size={15} /></button>}
      </div>
      <Notice error={!rename ? error : ""} />
      <div className="thread-list">
        {query !== term ? <Busy label="正在搜索…" /> : current.error ? (
          <Notice error={current.error} retry={current.reload} />
        ) : !current.data ? <Busy /> : !current.data.length ? (
          <p>{term ? "未找到匹配的对话。" : "发送问题后，对话会保存在这里。"}</p>
        ) : current.data.map((t) => (
          <div key={t.id} className="thread-item">
            <div className={"thread " + (active === t.id ? "active" : "")}>
              <button className="thread-name" title={t.title} onClick={() => {
                open(t.id, term);
                setMenu("");
                setFilter("");
              }}>
                {t.pinned ? <Pin size={15} className="pin" aria-label="已置顶" /> : <MessageSquare size={15} />}
                <span className="truncate">{t.title}</span>
              </button>
              <button className="icon" aria-expanded={menu === t.id} aria-label={"管理对话 " + t.title}
                onClick={() => setMenu(menu === t.id ? "" : t.id)}>
                <Ellipsis />
              </button>
            </div>
            {menu === t.id && (
              <div className="thread-options">
                <button disabled={saving} onClick={() => patch(t, { pinned: !t.pinned })}>
                  {t.pinned ? <PinOff size={14} /> : <Pin size={14} />}{t.pinned ? "取消置顶" : "置顶"}
                </button>
                <button disabled={saving} onClick={() => { edit(t); setError(""); }}>
                  <Pencil size={14} />重命名
                </button>
                <button className="delete" aria-label={"删除对话 " + t.title} disabled={saving} onClick={() => remove(t)}>
                  <Trash2 size={14} />删除
                </button>
              </div>
            )}
          </div>
        ))}
      </div>
      {rename && (
        <Modal title="重命名对话" close={closeRename} locked={saving}>
          <form onSubmit={(e) => {
            e.preventDefault();
            const title = String(new FormData(e.currentTarget).get("title")).trim();
            if (!title) return setError("请输入对话标题。");
            void patch(rename, { title });
          }}>
            <label className="field">对话标题
              <input name="title" required maxLength={100} defaultValue={rename.title} autoFocus
                onFocus={(e) => e.target.select()} />
            </label>
            <Notice error={error} />
            <div className="actions">
              <button className="btn" type="button" disabled={saving} onClick={closeRename}>取消</button>
              <button className="btn primary" disabled={saving}>{saving ? "保存中…" : "保存标题"}</button>
            </div>
          </form>
        </Modal>
      )}
      {deleting && (
        <Confirm title="删除对话？" description={`将永久删除「${deleting.title}」中的所有消息、引用和收藏。`}
          close={() => remove(undefined)} remove={async () => {
            await api(path + "/" + deleting.id, "DELETE");
            refresh();
            if (active === deleting.id) open();
          }} />
      )}
    </div>
  );
});
