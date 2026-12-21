import { useEffect, useRef, useState } from "react";
import { MessagesSquare, PenLine, X } from "lucide-react";
import { NoteEditor } from "../ui/note-editor";
import type { Doc } from "../lib/api";

export function SelectionBar({ doc, page, busy, draft, ask }: {
  doc: Doc; page: number; busy: boolean; draft: string; ask: (question: string) => void;
}) {
  const bar = useRef<HTMLDivElement>(null);
  const [quote, setQuote] = useState("");
  const [writing, write] = useState(false);
  const [saved, mark] = useState(false);
  useEffect(() => {
    const root = bar.current?.closest(".reader");
    function capture() {
      const sel = window.getSelection();
      if (!root || !sel?.rangeCount || sel.isCollapsed) return;
      const range = sel.getRangeAt(0);
      const inside = Array.from(root.querySelectorAll(".pdf-text, .text-viewport article, .ocr-text article"))
        .some((el) => el.contains(range.commonAncestorContainer));
      if (!inside || writing) return;
      const text = sel.toString().trim();
      if (text) {
        setQuote(text);
        mark(false);
      }
    }
    document.addEventListener("selectionchange", capture);
    return () => document.removeEventListener("selectionchange", capture);
  }, [writing]);
  function clear() {
    setQuote("");
    window.getSelection()?.removeAllRanges();
  }
  const question = "「" + quote + "」\n" + (draft.trim() || "请结合这份文档解释这段话。");
  return (
    <div className="selection-bar" ref={bar}>
      {quote ? <>
        <div className="row">
          <span className="truncate">{quote}</span>
          <button className="icon" aria-label="取消选文" onClick={clear}><X size={14} /></button>
        </div>
        <div className="row">
          <button className="textbtn" disabled={busy || question.length > 600} onClick={() => {
            ask(question); clear();
          }}><MessagesSquare size={15} />划词提问</button>
          <button className="textbtn" disabled={quote.length > 1200} onClick={() => write(true)}>
            <PenLine size={15} />记笔记</button>
          <small>{quote.length > 1200 ? "请缩短选文至 1200 字内" : question.length > 600 ?
            "选文和问题合计限 600 字" : "填入草稿后再发送"}</small>
        </div>
      </> : <small role="status">{saved ? "已保存到「收藏与笔记」" : "选中原文，可提问或记笔记"}</small>}
      {writing && <NoteEditor baseId={doc.knowledge_base_id}
        source={{ document_id: doc.id, page, filename: doc.filename, quote }}
        close={() => write(false)} saved={() => { write(false); clear(); mark(true); }} />}
    </div>
  );
}
