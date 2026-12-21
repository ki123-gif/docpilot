"use client";

import { useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, Minus, Plus } from "lucide-react";
import type { PDFDocumentLoadingTask, PDFDocumentProxy, RenderTask, TextLayer } from "pdfjs-dist";
import { readPDF, problem, useData, type Chunk } from "../lib/api";
import { Busy, Notice } from "../ui/common";

type PDF = { file: PDFDocumentProxy; lib: typeof import("pdfjs-dist") };
export type Location = { page: number; quote?: string };

function simplify(value: string) {
  return value.normalize("NFKC").replace(/[\s\u00ad\u200b\ufeff]/gu, "");
}

// Search across glyph runs and line breaks. Keep the original glyphs and transforms
// so a partial match highlights only the quoted characters, not the whole line.
function highlight(spans: HTMLElement[], quote: string) {
  const target = simplify(quote);
  if (!target) return false;
  const parts = spans.map((span) => simplify(span.textContent || ""));
  const start = parts.join("").indexOf(target);
  if (start < 0) return false;
  const end = start + target.length;
  let position = 0;
  for (const [i, span] of spans.entries()) {
    const next = position + parts[i].length;
    if (position < end && next > start && parts[i]) {
      const raw = span.textContent || "";
      let from = raw.length, to = 0, index = 0, offset = position;
      for (const ch of raw) {
        const count = simplify(ch).length;
        if (count && offset < end && offset + count > start) {
          from = Math.min(index, from);
          to = index + ch.length;
        }
        offset += count;
        index += ch.length;
      }
      if (to > from) {
        const mark = document.createElement("mark");
        mark.textContent = raw.slice(from, to);
        span.replaceChildren(raw.slice(0, from), mark, raw.slice(to));
      }
    }
    position = next;
    if (next >= end) break;
  }
  return true;
}

function ScanText({ path, page }: { path: string; page: number }) {
  const chunks = useData<Chunk[]>(path + "/chunks?page_number=" + page, true);
  return (
    <details className="ocr-text">
      <summary>本页 OCR 文字 · 请核对扫描原件</summary>
      {chunks.error ? <Notice error={chunks.error} retry={chunks.reload} /> : !chunks.data ? <Busy /> :
        chunks.data.map((chunk, i) => <div key={chunk.id}>
          {chunks.data!.length > 1 && <small>片段 {i + 1}</small>}
          <article>{chunk.content}</article>
        </div>)}
    </details>
  );
}

function Sheet({ pdf, location, zoom, ocr }: { pdf: PDF; location: Location; zoom: number; ocr: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  const surface = useRef<{ paper: HTMLDivElement; text: HTMLDivElement; layer: TextLayer } | null>(null);
  const [width, resize] = useState(0);
  const [status, report] = useState("loading");
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    let measured = 0;
    const observer = new ResizeObserver(([entry]) => {
      const next = Math.floor(entry.contentRect.width);
      if (next < 1 || next === measured) return;
      clearTimeout(timer);
      if (!measured) resize(next);
      else timer = setTimeout(() => resize(next), 80);
      measured = next;
    });
    observer.observe(box.current!);
    return () => { clearTimeout(timer); observer.disconnect(); };
  }, []);
  useEffect(() => {
    if (width < 1) return;
    const slot = box.current!;
    let stopped = false;
    let render: RenderTask | undefined;
    let building: TextLayer | undefined;
    async function draw() {
      const page = await pdf.file.getPage(location.page);
      if (stopped) return;
      const original = page.getViewport({ scale: 1 });
      const scale = Math.min(width / original.width * zoom, 5000 / Math.max(original.height, original.width));
      const view = page.getViewport({ scale });
      // Resize the existing text layer in place so a selection survives zoom
      // and responsive layout changes. Swap in a fresh bitmap only once ready.
      const current = surface.current;
      const paper = current?.paper ?? document.createElement("div");
      paper.className = "pdf-paper";
      paper.style.width = view.width + "px";
      paper.style.height = view.height + "px";
      paper.style.setProperty("--total-scale-factor", String(scale * page.userUnit));
      const canvas = document.createElement("canvas");
      const ratio = Math.min(2.5, Math.max(1.5, devicePixelRatio), Math.sqrt(8000000 / (view.width * view.height)));
      canvas.width = Math.ceil(view.width * ratio);
      canvas.height = Math.ceil(view.height * ratio);
      canvas.setAttribute("aria-hidden", "true");
      const text = current?.text ?? document.createElement("div");
      if (current) {
        current.layer.update({ viewport: view });
      } else {
        text.className = "pdf-text";
        paper.append(text);
        slot.replaceChildren(paper);
        building = new pdf.lib.TextLayer({ container: text, viewport: view, textContentSource: page.streamTextContent() });
      }
      render = page.render({ canvas, viewport: view, transform: [ratio, 0, 0, ratio, 0, 0] });
      await Promise.all([render.promise, building?.render()]);
      if (stopped) return;
      if (building) {
        if (location.quote) highlight(building.textDivs, location.quote);
        surface.current = { paper, text, layer: building };
        building = undefined;
        paper.prepend(canvas);
      } else {
        paper.querySelector("canvas")!.replaceWith(canvas);
      }
      slot.scrollTo(0, 0);
      const mark = text.querySelector("mark");
      if (mark) {
        const r = mark.getBoundingClientRect(), bounds = slot.getBoundingClientRect();
        slot.scrollTo(Math.max(0, r.left - bounds.left - 40), Math.max(0, r.top - bounds.top - slot.clientHeight / 3));
      }
      report(location.quote && !mark ? "missing" : "ready");
    }
    draw().catch(() => { if (!stopped) report("error"); });
    return () => {
      stopped = true;
      render?.cancel();
      building?.cancel();
    };
  }, [width, pdf, location.page, location.quote, zoom]);
  return (
    <>
      {location.quote && (
        <div className="quote-strip">
          <strong>{ocr ? "OCR 引用 · 请与下方扫描页核对" : status === "missing" ? "已跳转到原页，文字排版差异导致无法精确高亮" : "引用原文"}</strong>
          <p>{location.quote}</p>
        </div>
      )}
      {status === "error" && <Notice error="此页无法显示，请尝试翻页或重新打开。" />}
      <div className="pdf-viewport" ref={box} aria-label={"PDF 第 " + location.page + " 页"} />
    </>
  );
}

export default function PDFReader({ path, location, jump, ocr }: {
  ocr: boolean;
  path: string; location: Location; jump: (location: Location) => void;
}) {
  const [pdf, loaded] = useState<PDF>();
  const [error, fail] = useState("");
  const [zoom, change] = useState(1);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    let task: PDFDocumentLoadingTask | undefined;
    async function load() {
      const [lib, data] = await Promise.all([import("pdfjs-dist"), readPDF(path, signal)]);
      if (signal.aborted) return;
      const root = new URL("/pdf-assets/", window.location.origin).href;
      lib.GlobalWorkerOptions.workerSrc = root + "pdf.worker.min.mjs?v=" + lib.version;
      task = lib.getDocument({
        data, cMapUrl: root + "cmaps/", cMapPacked: true, standardFontDataUrl: root + "standard_fonts/",
        wasmUrl: root + "wasm/", iccUrl: root + "iccs/", maxImageSize: 32000000,
      });
      const file = await task.promise;
      if (!signal.aborted) loaded({ lib, file });
    }
    load().catch((e) => { if (!signal.aborted) fail(problem(e)); });
    return () => {
      controller.abort();
      void task?.destroy();
    };
  }, [path]);
  if (error) return <Notice error={error} />;
  if (!pdf) return <Busy label="正在打开 PDF…" />;
  const page = location.page, total = pdf.file.numPages;
  return (
    <>
      <div className="pdf-tools">
        <button className="icon" aria-label="上一页" disabled={page <= 1} onClick={() => jump({ page: page - 1 })}><ChevronLeft /></button>
        <form key={page} onSubmit={(e) => {
          e.preventDefault();
          const next = Number(new FormData(e.currentTarget).get("page"));
          if (Number.isInteger(next) && next > 0 && next <= total) jump({ page: next });
        }}>
          <input aria-label="跳转页码" name="page" defaultValue={page} inputMode="numeric" required /> / {total}
        </form>
        <button className="icon" aria-label="下一页" disabled={page >= total} onClick={() => jump({ page: page + 1 })}><ChevronRight /></button>
        <button className="icon" aria-label="缩小" disabled={zoom <= 0.75} onClick={() => change(zoom - 0.25)}><Minus /></button>
        <button className="textbtn" title="适应宽度" onClick={() => change(1)}>{Math.round(zoom * 100)}%</button>
        <button className="icon" aria-label="放大" disabled={zoom >= 3} onClick={() => change(zoom + 0.25)}><Plus /></button>
      </div>
      {ocr && <ScanText key={page} path={path} page={page} />}
      <Sheet key={JSON.stringify([page, location.quote])} pdf={pdf} location={location} zoom={zoom} ocr={ocr} />
    </>
  );
}
