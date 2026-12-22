import { BookOpen, ChevronDown, FileText } from "lucide-react";
import { Mark } from "../ui/common";
import { isPdf, isImage, unitOf, scopeName, scopeFiles, type Scope, type Doc, type Source } from "../lib/api";
import { groupCitations } from "./chat-state.mts";
import Markdown from "./markdown";

export function Bubble({
  role,
  content,
  citations = [],
  scope,
  pending = false,
  ungrounded = false,
  docs,
  onCite,
  tools,
  hit,
}: {
  tools?: React.ReactNode;
  hit?: boolean;
  role: string;
  content: string;
  citations?: Source[];
  scope?: Scope | null;
  pending?: boolean;
  ungrounded?: boolean;
  docs?: Doc[];
  onCite?: (source: Source) => void;
}) {
  const grouped = role === "assistant" && !!scope;
  const groups = groupCitations(citations, grouped ? scope : undefined);
  return (
    <article className={"bubble " + role + (grouped ? " multi-answer" : "") + (pending ? " generating" : "") + (hit ? " search-hit" : "")}>
      {role === "assistant" && (
        <div className="author">
          <Mark />
          DocPilot
          {ungrounded && <small>未引用文档</small>}
        </div>
      )}
      {role === "user" && scope && <small className="past-scope">{scopeName(scope)} · {scopeFiles(scope, docs ?? [])}</small>}
      <div className="answer-text">
        {role === "assistant" && !pending ? <Markdown text={content} /> : content}
        {pending && <i />}
      </div>
      {citations.length > 0 && (
        <div className="sources">
          <small>引用来源 · {grouped ? groups.length + " 份文档 · " + citations.length + " 处原文" : citations.length}</small>
          {groups.map(([first, ...more], i) => {
            const available = docs?.some((d) => d.id === first.document_id);
            return <details key={first.chunk_id + i} onToggle={(e) => {
              if (e.currentTarget.open && available) onCite?.(first);
            }}>
              <summary>
                <FileText size={15} />
                <span className="truncate">{first.filename}</span>
                <span className="source-page">{more.length ? (more.length + 1) + " 处原文" : "第 " + first.page_number + " " + unitOf(first.filename)}</span>
                <ChevronDown size={15} />
              </summary>
              {[first, ...more].map((c, index) => (
                <div key={c.chunk_id + index}>
                  {!!more.length && <small>第 {c.page_number} {unitOf(c.filename)}</small>}
                  <blockquote>{c.text}</blockquote>
                  {available && <button className="textbtn source-jump" onClick={() => onCite?.(c)}>
                    <BookOpen size={15} />{isPdf(c.filename) ? "在 PDF 中打开" : isImage(c.filename) ? "对照原图" : "查看原文段落"}
                  </button>}
                </div>
              ))}
              {!available && <small>原文档已不可用，以上为历史摘录。</small>}
            </details>;
          })}
        </div>
      )}
      {tools}
    </article>
  );
}
