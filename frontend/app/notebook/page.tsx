"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { ArrowUpRight, Bookmark, BookOpen, NotebookPen, PenLine, Plus, Search, Trash2 } from "lucide-react";
import { api, dateOf, unitOf, useData, type Entry } from "../lib/api";
import { Busy, Confirm, Empty, NoBase, Notice } from "../ui/common";
import { NoteEditor } from "../ui/note-editor";
import { Protected, useSession } from "../ui/workspace";
import Markdown from "../chat/markdown";

export default function Page() {
  return <Protected><Notebook /></Protected>;
}

const tabs = [["all", "全部"], ["answers", "收藏回答"], ["notes", "我的笔记"]] as const;

function Notebook() {
  const query = useSearchParams();
  const libraries = useSession().libraries;
  const saved = useData<Entry[]>("/notebook", true);
  const [base, select] = useState("");
  const tab = query.get("tab");
  const [filter, change] = useState<"answers" | "notes" | "all">(tab === "answers" || tab === "notes" ? tab : "all");
  const [term, search] = useState("");
  const [editor, edit] = useState<Entry | "new">();
  const [removing, remove] = useState<Entry>();
  if (libraries.error) return <Notice error={libraries.error} retry={libraries.reload} />;
  if (!libraries.data) return <Busy />;
  if (!libraries.data.length) return <NoBase />;
  const rows = (saved.data ?? []).filter((entry) =>
    (!base || entry.knowledge_base_id === base) && [entry.body, entry.question, entry.filename, entry.quote]
      .some((value) => value?.toLowerCase().includes(term.trim().toLowerCase())));
  const notes = rows.filter((entry) => !entry.message_id);
  const answers = rows.filter((entry) => entry.message_id);
  const groups = { all: rows, answers, notes };
  const items = groups[filter];
  return (
    <div className="notebook">
      <div className="heading">
        <h1>收藏与笔记</h1>
        <button className="btn primary" onClick={() => edit("new")}><Plus />新建笔记</button>
      </div>
      <div className="book-filter">
        <div className="book-tabs" role="group" aria-label="内容类型">
          {tabs.map(([key, label]) => <button key={key} aria-pressed={filter === key} onClick={() => change(key)}>
            {label}<span>{groups[key].length}</span>
          </button>)}
        </div>
        <select aria-label="按知识库筛选" value={base} onChange={(e) => select(e.target.value)}>
          <option value="">全部知识库</option>
          {libraries.data.map((lib) => <option key={lib.id} value={lib.id}>{lib.name}</option>)}
        </select>
        <label><Search size={16} /><input value={term} type="search" aria-label="搜索收藏与笔记"
          placeholder="搜索问题、原文和笔记" onChange={(e) => search(e.target.value)} /></label>
      </div>
      {saved.error ? <Notice error={saved.error} retry={saved.reload} /> : saved.loading || !saved.data ? <Busy /> :
        !items.length ? <div className="panel"><Empty icon={NotebookPen}
          title={term || base ? "没有匹配的内容" : filter === "answers" ? "暂无收藏" : "还没有笔记"}>
          <p>{term || base ? "试试其他关键词或知识库。" : "点击回答下方的书签，或在阅读原文时选中文字记笔记。"}</p>
        </Empty></div> : items.map((item) => (
          <EntryView key={item.id} item={item} library={libraries.data?.find((b) => b.id === item.knowledge_base_id)?.name}
            edit={() => edit(item)} remove={() => remove(item)} />
        ))}
      {editor && <NoteEditor item={editor === "new" ? undefined : editor}
        baseId={editor === "new" ? base || libraries.data[0].id : editor.knowledge_base_id}
        close={() => edit(undefined)} saved={() => {
          if (editor === "new") { select(""); change("notes"); }
          search(""); edit(undefined); saved.reload();
        }} />}
      {removing && <Confirm title={removing.message_id ? "取消收藏？" : "删除笔记？"}
        description={removing.message_id ? "原回答仍保留在对话中。" : "将永久删除笔记「" + removing.body.slice(0, 40) + (removing.body.length > 40 ? "…" : "") + "」及其摘录。原文档不受影响。"}
        close={() => remove(undefined)} remove={async () => {
          await api("/notebook/" + removing.id, "DELETE");
          saved.reload();
        }} />}
    </div>
  );
}

function EntryView({ item, library, edit, remove }: {
  item: Entry; library?: string; edit: () => void; remove: () => void;
}) {
  const [expanded, toggle] = useState(false);
  const answer = !!item.message_id;
  const link = "/chat?base=" + item.knowledge_base_id;
  const long = item.body.length > 240 || item.body.split("\n").length > 5;
  return (
    <article className="panel book-item">
      <div className="row book-meta">
        {answer ? <Bookmark size={16} /> : <NotebookPen size={16} />}
        <b>{answer ? "收藏回答" : "笔记"}</b>
        <span className="truncate">{library}</span>
        <small>{dateOf(item.updated_at)}</small>
      </div>
      {item.question && <h2>{item.question}</h2>}
      {item.filename && <blockquote>
        <small>{item.filename} · 第 {item.page} {unitOf(item.filename)}{!item.document_id && " · 原文已删除"}</small>
        <p>{item.quote}</p>
      </blockquote>}
      <div className={long && !expanded ? "entry-preview" : undefined}>
        {answer ? <Markdown text={item.body} /> : <p className="note-body">{item.body}</p>}
      </div>
      {long && <button className="textbtn" aria-expanded={expanded} onClick={() => toggle(!expanded)}>{expanded ? "收起" : "展开全文"}</button>}
      <footer>
        {answer && <Link href={link + "&thread=" + item.conversation_id + "&message=" + item.message_id}>
          回到对话<ArrowUpRight size={15} /></Link>}
        {item.document_id && <Link href={link + "&doc=" + item.document_id + "&entry=" + item.id}>
          <BookOpen size={15} />查看原文</Link>}
        {!answer && <button className="textbtn" onClick={edit}><PenLine size={14} />编辑笔记</button>}
        <button className="icon delete" aria-label={answer ? "取消收藏" : "删除笔记"} title={answer ? "取消收藏" : "删除笔记"}
          onClick={remove}>{answer ? <Bookmark size={16} fill="currentColor" /> : <Trash2 size={16} />}</button>
      </footer>
    </article>
  );
}
