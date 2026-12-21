"use client";

import { useEffect, useRef, useState } from "react";
import { ArrowUpRight, BookOpen, ChevronDown, FileText, ListTree, Sparkles, X } from "lucide-react";
import { api, kb, problem, isPdf, isImage, unitOf, type Doc, type Digest, type Synthesis } from "../lib/api";
import { Busy, Modal, Notice } from "../ui/common";
import PDFReader, { type Location } from "./pdf-reader";
import Markdown from "./markdown";
import { SelectionBar } from "./selection-bar";
import TextReader from "./text-reader";

export type Reading = { id: string; at?: Location };

export default function Reader({ selected, docs, current, digest, error, generation, busy, draft, change, close, ask, back }: {
  selected: Doc; docs: Doc[]; current: Reading; digest?: Digest; error?: string; generation: string;
  draft: string; busy: boolean; change: (next: Reading) => void; close: () => void;
  ask: (question: string) => void; back: () => void;
}) {
  const [ai, update] = useState<Synthesis>();
  const [working, start] = useState(false);
  const [failure, fail] = useState("");
  const [confirm, prompt] = useState(false);
  const task = useRef<AbortController | null>(null);
  useEffect(() => () => task.current?.abort(), []);
  const path = kb(selected.knowledge_base_id) + "/documents/" + selected.id;
  const jump = (at: Location) => change({ id: selected.id, at });
  const local = generation === "local";
  const pdf = isPdf(selected.filename);
  const image = isImage(selected.filename);
  const unit = unitOf(selected.filename);
  async function generate() {
    if (task.current) return;
    const controller = new AbortController();
    task.current = controller;
    prompt(false);
    start(true);
    fail("");
    try {
      const body = await api<Synthesis>(path + "/synthesis?generation=" + encodeURIComponent(generation),
        "POST", undefined, controller.signal);
      if (!controller.signal.aborted) update(body);
    } catch (err) {
      if (!controller.signal.aborted) fail(problem(err));
    } finally {
      task.current = null;
      start(false);
    }
  }
  return (
    <aside className="reader" aria-label="文档阅读器">
      <header className="reader-head">
        <label>
          <FileText size={17} />
          <select aria-label="选择阅读文档" value={selected.id}
            onChange={(e) => change({ id: e.target.value })}>
            {docs.map((doc) => <option key={doc.id} value={doc.id}>{doc.filename}</option>)}
          </select>
          <ChevronDown size={15} />
        </label>
        <button className="textbtn reader-back" onClick={back}>返回提问</button>
        <button className="icon" aria-label="关闭阅读器" onClick={close}><X /></button>
      </header>
      <div className="reading-tabs" role="group" aria-label="阅读视图">
        <button aria-pressed={!current.at} onClick={() => change({ id: selected.id })}>
          <ListTree size={16} />全文总结
        </button>
        <button aria-pressed={!!current.at} onClick={() => jump(current.at ?? { page: 1 })}>
          <BookOpen size={16} />{pdf ? "PDF 原文" : image ? "原图与文字" : "文档原文"}
        </button>
        <small>{selected.page_count} {unit}</small>
      </div>
      {current.at ? (
        pdf ? <PDFReader path={path} location={current.at} jump={jump} ocr={!!selected.ocr_pages?.includes(current.at.page)} /> :
          <TextReader image={image} path={path} location={current.at} count={selected.page_count} jump={jump} />
      ) : error ? <Notice error={error} /> : !digest ? (
        <Busy label="正在分析全文…" />
      ) : (
        <div className="digest">
          <section className="digest-summary">
            <div className="row between">
              <h3>{ai ? "AI 摘要" : "内容速览"}</h3>
              {!ai && <button className="textbtn" disabled={working}
                onClick={() => local ? generate() : prompt(true)}>
                <Sparkles size={15} />{working ? "正在提炼…" : "生成 AI 摘要"}
              </button>}
            </div>
            {ai ? <Markdown text={ai.summary} /> : (
              <p>{digest.overview}</p>
            )}
            <small>{ai ? "根据下方摘录生成，请核对原文" : "本地提取 · 已分析 " + digest.readable_pages + " " + unit + "文字"}</small>
            {!!selected.ocr_pages?.length && <small>{pdf ? selected.ocr_pages.length + " 页使用了本地 OCR" : "图片文字由本地 OCR 识别"}，请核对原件。</small>}
            <Notice error={failure} />
          </section>
          <section>
            <h3>推荐问题</h3>
            <div className="reading-questions">
              {(ai?.questions ?? digest.questions).map((question) => (
                <button key={question} disabled={busy} onClick={() => ask(question)}>
                  {question}<ArrowUpRight size={16} />
                </button>
              ))}
            </div>
          </section>
          {digest.outline.length > 0 && (
            <details className="outline-list">
              <summary>章节导航 · {digest.outline.length}</summary>
              {digest.outline.map((item) => (
                <button key={item.title} onClick={() => jump({ page: item.page_number, quote: item.title })}>
                  <span className="truncate">{item.title}</span><small>第 {item.page_number} {unit}</small>
                </button>
              ))}
            </details>
          )}
          <section>
            <h3>全文要点 <small>点击查看原文</small></h3>
            {digest.points.map((point, i) => (
              <button className="digest-point" key={i}
                onClick={() => jump({ page: point.page_number, quote: point.text })}>
                <span><b>{point.topic}</b><small>第 {point.page_number} {unit}</small></span>
                {point.topic !== point.text && <span>{point.text}</span>}
              </button>
            ))}
          </section>
        </div>
      )}
      {current.at && <SelectionBar key={current.at.page} doc={selected} page={current.at.page}
        draft={draft} busy={busy} ask={ask} />}
      {confirm && (
        <Modal title="使用 DeepSeek 生成摘要？" close={() => prompt(false)}>
          <p>将下方「全文要点」中的 {digest?.points.length} 条原文摘录发送给 DeepSeek，用于生成摘要和推荐问题。短文档可能包含全部正文，按 API 用量计费。</p>
          <div className="actions">
            <button className="btn" onClick={() => prompt(false)}>取消</button>
            <button className="btn primary" onClick={generate}>发送摘录并生成</button>
          </div>
        </Modal>
      )}
    </aside>
  );
}
