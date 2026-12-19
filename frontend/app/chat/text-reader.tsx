import { useEffect, useRef } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useData, type Chunk } from "../lib/api";
import { Busy, Notice } from "../ui/common";
import type { Location } from "./pdf-reader";

export default function TextReader({ path, location, count, jump }: {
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
      {chunk.error ? <Notice error={chunk.error} retry={chunk.reload} /> : !chunk.data ? <Busy /> : (
        <div key={page} className="text-viewport">
          <small>提取正文 · 按文本长度分段</small>
          <article>{index >= 0 && quote ? (
            <>{text.slice(0, index)}<mark ref={target}>{quote}</mark>{text.slice(index + quote.length)}</>
          ) : text}</article>
        </div>
      )}
    </>
  );
}
