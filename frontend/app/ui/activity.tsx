import Link from "next/link";
import { ArrowUpRight, Bookmark, NotebookPen } from "lucide-react";
import type { Overview } from "../lib/api";

export function Activity({ data }: { data: Overview }) {
  const week = data.daily_questions;
  const max = Math.max(1, ...week);
  const total = week.reduce((a,b) => a + b, 0);
  return (
    <div className="study-row">
      <section className="panel activity-panel">
        <div>
          <h2>近七天提问</h2>
          <strong>{total}</strong> 次
          <small>北京时间 · 含今天</small>
        </div>
        <div className="week-chart" aria-label="近七天提问次数">
          {week.map((count, i) => {
            const label = i === 6 ? "今天" : i === 5 ? "昨天" : (6 - i) + "天前";
            return <div key={i} title={label + " · " + count + " 次"} aria-label={label + "提问 " + count + " 次"}>
              <span>{count}</span>
              <i style={{ height: 3 + count / max * 46 }} />
              <small>{label}</small>
            </div>;
          })}
        </div>
      </section>
      <section className="panel desk-book">
        <header>
          <h2>收藏与笔记</h2>
          <Link href="/notebook" aria-label="查看全部收藏与笔记">查看全部<ArrowUpRight /></Link>
        </header>
        <div>
          <Link href="/notebook?tab=answers"><Bookmark size={17} />收藏回答<b>{data.bookmarks}</b></Link>
          <Link href="/notebook?tab=notes"><NotebookPen size={17} />我的笔记<b>{data.notes}</b></Link>
        </div>
      </section>
    </div>
  );
}
