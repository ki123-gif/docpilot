import { useState } from "react";
import Link from "next/link";
import { Check, ChevronDown, Files, Scale, MessagesSquare, X } from "lucide-react";
import { scopeFiles, scopeName, type Doc, type Scope } from "../lib/api";
import { Modal } from "../ui/common";

export const overviewQuestion = "对比所选文档的主要异同";

export function ScopePicker({ docs, active, selected, busy, cloud, change }: {
  docs: Doc[]; active?: Scope; selected?: Doc; busy: boolean; cloud: boolean;
  change: (value?: Scope) => void;
}) {
  const [open, show] = useState(false);
  const [task, choose] = useState<Scope["task"]>("compare");
  const [ids, select] = useState<string[]>([]);
  const [query, filter] = useState("");
  const items = docs.filter((d) => d.filename.toLowerCase().includes(query.trim().toLowerCase()));
  return (
    <div className={"scope-picker" + (active ? " scoped" : "")}>
      <button disabled={busy} className="scope-trigger" aria-label="多文档问答与对比" onClick={() => {
        filter("");
        choose(active?.task ?? "compare");
        select(active ? active.ids.filter((id) => docs.some((d) => d.id === id)) : selected ? [selected.id] : []);
        show(true);
      }}>
        <Files size={15} />
        {active ? <><b>{scopeName(active)} · {active.ids.length} 份</b>
          <span className="truncate">{scopeFiles(active, docs)}</span></> : <span>多文档<span className="scope-extra">问答与对比</span></span>}
        <ChevronDown size={14} />
      </button>
      {active && <button className="scope-clear" disabled={busy} aria-label="退出多文档" onClick={() => change()}>
        <X size={15} />
      </button>}
      {open && <Modal title="多文档问答与对比" close={() => show(false)}>
        <div className="select-docs">
          <div className="task-buttons" role="group" aria-label="多文档任务">
            <button aria-pressed={task === "compare"} onClick={() => choose("compare")}><Scale size={16} />对比分析</button>
            <button aria-pressed={task === "ask"} onClick={() => choose("ask")}><MessagesSquare size={16} />联合问答</button>
          </div>
          <p>{task === "compare" ? "在本机并列原文，检查相同表述和同一指标的数值差异。可指定要对比的内容。"
            : cloud ? "综合所选文档回答。问题、相关追问和匹配的原文会发送给 DeepSeek，按用量计费。"
            : "从所选文档中分别检索相关片段，再由本地模型综合回答。"}</p>
          <div className="row between"><strong>选择 2–4 份文档</strong><small>已选 {ids.length} 份</small></div>
          {docs.length > 6 && <input type="search" aria-label="筛选文件" placeholder="按文件名筛选"
            value={query} onChange={(e) => filter(e.target.value)} />}
          <div className="selection-list">
            {!items.length && <p>没有匹配的文档。</p>}
            {items.map((doc) => {
              const checked = ids.includes(doc.id);
              return <label key={doc.id}>
                <input type="checkbox" checked={checked} disabled={!checked && ids.length >= 4}
                  onChange={() => select(checked ? ids.filter((id) => id !== doc.id) : [...ids, doc.id])} />
                <span>{doc.filename}</span>
                {checked && <Check size={16} aria-hidden="true" />}
              </label>;
            })}
          </div>
          {docs.length < 2 && <p>还需要一份已就绪的文档。
            <Link className="textbtn" href={"/documents?base=" + docs[0]?.knowledge_base_id}>去上传</Link>
          </p>}
          <div className="actions">
            <button className="btn" onClick={() => show(false)}>取消</button>
            <button className="btn primary" disabled={ids.length < 2} onClick={() => {
              change({ task, ids });
              show(false);
            }}>应用选择</button>
          </div>
        </div>
      </Modal>}
    </div>
  );
}
