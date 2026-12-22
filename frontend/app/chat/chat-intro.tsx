import Link from "next/link";
import { ArrowUpRight, BookOpen, Upload } from "lucide-react";
import type { Base, Doc, Scope } from "../lib/api";
import { Mark } from "../ui/common";
import type { Reading } from "./reader";

export function ChatIntro({ base, docs, selected, scope, chat, suggestions, fillQuestion, showReader }: {
  base: Base;
  docs: Doc[];
  selected?: Doc;
  scope?: Scope;
  chat: boolean;
  suggestions: string[];
  fillQuestion: (question: string) => void;
  showReader: (next: Reading) => void;
}) {
  const compare = scope?.task === "compare";
  return (
    <div className="intro">
      <div className="intro-mark" aria-hidden="true">
        <svg viewBox="0 0 216 72" fill="none" className="intro-trail">
          <path d="M4 43C35 63 68 61 65 42C62 25 41 39 58 53C73 65 89 51 98 44"
            stroke="currentColor" strokeDasharray="3 5" strokeWidth="1.6" strokeLinecap="round" />
          <path d="M146 17l7-6m-5 17 10-1m-22-19 2-5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
        </svg>
        <Mark />
      </div>
      <h1>{chat ? "今天想聊什么？" : compare ? "想比较哪些内容？" : "想了解什么？"}</h1>
      <p>
        {chat
          ? "可以讨论想法、写作或翻译。自由聊天不会读取知识库文档。"
          : scope ? "已选择 " + scope.ids.length + " 份文档。" + (compare
            ? "直接发送可对比要点，也可以输入想比较的具体指标。" : "我会分别检索，再综合原文回答。")
          : docs.length
            ? selected ? `当前只检索「${selected.filename}」，回答附有原文位置和摘录。`
              : `我会从「${base.name}」的 ${docs.length} 份文档中查找答案，标明原文位置和出处。`
            : "上传 PDF、Word、TXT、Markdown 或 PNG/JPEG 图片后可以查阅原文，也可以直接切换到自由聊天。"}
      </p>
      {chat || docs.length ? (
        <div className={chat ? "suggestions general" : "suggestions"}>
          {!chat && !scope && !selected && (
            <button className="btn" onClick={() => showReader({ id: docs[0].id })}>
              <BookOpen size={17} aria-hidden="true" />查看全文总结
            </button>
          )}
          {suggestions.map((q) => (
            <button
              key={q}
              className="btn"
              onClick={() => fillQuestion(q)}
            >
              <span>{q}</span><ArrowUpRight size={16} aria-hidden="true" />
            </button>
          ))}
        </div>
      ) : (
        <Link className="btn primary" href={"/documents?base=" + base.id}>
          <Upload />
          上传文档
        </Link>
      )}
    </div>
  );
}
