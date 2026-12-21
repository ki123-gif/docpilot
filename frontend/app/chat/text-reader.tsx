import Image from "next/image";
import { useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useData, problem, readImage, type Chunk } from "../lib/api";
import { Busy, Notice } from "../ui/common";
import type { Location } from "./pdf-reader";

function OriginalImage({ path }: { path: string }) {
  const [src, setSrc] = useState("");
  const [error, fail] = useState("");
  const [zoom, enlarge] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    let url = "";
    readImage(path, controller.signal).then((blob) => {
      if (controller.signal.aborted) return;
      url = URL.createObjectURL(blob);
      setSrc(url);
    }).catch((e) => { if (!controller.signal.aborted) fail(problem(e)); });
    return () => {
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [path]);
  if (error) return <Notice error={error} />;
  if (!src) return <Busy label="正在打开原图…" />;
  return (
    <div className="original-image">
      <button onClick={() => enlarge(!zoom)} aria-pressed={zoom} aria-label={zoom ? "缩小原图" : "放大原图"}>
        <Image alt="上传的原图" src={src} width={1200} height={900} unoptimized
          onError={() => fail("原图显示失败，请重新打开文档。")} />
      </button>
    </div>
  );
}

export default function TextReader({ path, location, count, jump, image }: {
  image: boolean;
  path: string; location: Location; count: number; jump: (at: Location) => void;
}) {
  const { page, quote } = location;
  const chunk = useData<Chunk[]>(path + "/chunks?offset=" + (page - 1) + "&limit=1");
  const text = chunk.data?.[0]?.content ?? "";
  const index = quote ? text.indexOf(quote) : -1;
  const target = useRef<HTMLElement>(null);
  useEffect(() => {
    if (index !== -1) target.current?.scrollIntoView({ block: "center" });
  }, [index, location, text]);
  return (
    <>
      <div className="pdf-tools">
        <button className="icon" aria-label="上一段" disabled={page <= 1}
          onClick={() => jump({ page: page - 1 })}><ChevronLeft /></button>
        第 <input key={page} aria-label="跳转段落" type="number" min={1} max={count} defaultValue={page}
          onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }}
          onBlur={(e) => {
            const value = e.currentTarget.valueAsNumber;
            if (Number.isInteger(value) && value > 0 && value <= count && value !== page) jump({ page: value });
            else e.currentTarget.value = String(page);
          }} /> / {count} 段
        <button className="icon" aria-label="下一段" disabled={page >= count}
          onClick={() => jump({ page: page + 1 })}><ChevronRight /></button>
      </div>
      {image && <OriginalImage key={path} path={path} />}
      {chunk.error ? <Notice error={chunk.error} retry={chunk.reload} /> : !chunk.data ? <Busy /> : (
        <div key={page} className="text-viewport">
          <small>{image ? "本地 OCR · 数字和专有名词请核对原图" : "提取正文 · 按文本长度分段"}</small>
          <article>{index >= 0 && quote ? (
            <>{text.slice(0, index)}<mark ref={target}>{quote}</mark>{text.slice(index + quote.length)}</>
          ) : text}</article>
        </div>
      )}
    </>
  );
}
