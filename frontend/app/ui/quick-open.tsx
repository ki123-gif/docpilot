import { useEffect, useId, useRef, useState } from "react";
import {
  ArrowUpRight, CornerDownLeft, FileText, FolderOpen, MessageSquare, Plus, Search, X, type LucideIcon,
} from "lucide-react";
import { useData, type Base, type Overview } from "../lib/api";
import { Modal } from "./common";

type Entry = { name: string; url: string; Icon: LucideIcon; hint?: string };

export function QuickOpen({ pages, libraries, close, navigate }: {
  pages: Entry[]; libraries: Base[]; close: () => void; navigate: (url: string) => void;
}) {
  const recent = useData<Overview>("/overview");
  const [query, search] = useState("");
  const [index, select] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const id = useId();
  const entries: Entry[] = [
    ...pages,
    { name: "新建知识库", Icon: Plus, url: "/library?new=1" },
    ...libraries.map((b) => ({ name: b.name, hint: "知识库", url: "/documents?base=" + b.id, Icon: FolderOpen })),
    ...(recent.data?.recent_documents ?? []).map((d) => ({
      name: d.filename, hint: "最近文档", Icon: FileText,
      url: (d.status === "ready" ? "/chat" : "/documents") + "?base=" + d.knowledge_base_id + "&doc=" + d.id,
    })),
    ...(recent.data?.recent_conversations ?? []).map((t) => ({
      name: t.title, hint: "最近对话", Icon: MessageSquare, url: "/chat?base=" + t.knowledge_base_id + "&thread=" + t.id,
    })),
  ];
  const filter = query.trim().toLowerCase();
  const options = entries.filter((entry) => entry.name.toLowerCase().includes(filter));
  const active = Math.min(index, options.length - 1);
  useEffect(() => {
    const frame = requestAnimationFrame(() => input.current?.focus());
    return () => cancelAnimationFrame(frame);
  }, []);
  useEffect(() => {
    list.current?.children[active]?.scrollIntoView({ block: "nearest" });
  }, [active, filter]);
  return (
    <Modal title="快速打开" close={close}>
      <div className="quick-open">
        <div className="quick-input">
          <Search size={18} />
          <input ref={input} role="combobox" aria-label="查找页面、知识库和最近内容" autoComplete="off"
            aria-expanded="true" aria-controls={id} aria-activedescendant={active >= 0 ? id + active : undefined}
            value={query} placeholder="搜索页面、知识库、最近文档和对话"
            onChange={(e) => { search(e.target.value); select(0); }}
            onKeyDown={(e) => {
              if (!options.length || e.nativeEvent.isComposing) return;
              if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                e.preventDefault();
                select((active + (e.key === "ArrowDown" ? 1 : -1) + options.length) % options.length);
              } else if (e.key === "Enter") {
                e.preventDefault();
                navigate(options[active].url);
              }
            }} />
          {query && <button className="icon" aria-label="清空关键词" onClick={() => {
            search(""); select(0); input.current?.focus();
          }}><X size={15} /></button>}
        </div>
        <div id={id} role="listbox" aria-label="快速打开结果" ref={list} className="quick-results">
          {options.map(({ name, url, hint, Icon }, i) => (
            <button key={url} id={id + i} role="option" aria-selected={i === active} tabIndex={-1}
              onClick={() => navigate(url)}>
              <Icon size={17} /><span className="truncate">{name}</span><small>{hint ?? "页面"}</small>
              {i === active ? <CornerDownLeft size={15} /> : <ArrowUpRight size={15} />}
            </button>
          ))}
        </div>
        {!options.length && <p role="status">{recent.loading ? "查找中…" : "没有匹配的内容，换个关键词试试。"}</p>}
        {recent.error && <button className="textbtn" onClick={recent.reload}>重新加载最近内容</button>}
        <footer><span>↑ ↓ 选择　↵ 打开</span><span>Esc 关闭</span></footer>
      </div>
    </Modal>
  );
}
