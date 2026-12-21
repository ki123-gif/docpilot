"use client";
import { Activity } from "./ui/activity";
import Link from "next/link";
import { Plus, ArrowUpRight, ArrowRight, LibraryBig, Files, MessagesSquare } from "lucide-react";
import { Protected, useSession } from "./ui/workspace";
import { useData, nameOf, dateOf, type Overview } from "./lib/api";
import { Busy, Notice, Empty, MiniIcon, Status } from "./ui/common";
import { Landscape, driftPlane, resetPlane } from "./ui/landscape";

export default function Page() {
  return (
    <Protected>
      <Dashboard />
    </Protected>
  );
}
function Dashboard() {
  const { user, libraries } = useSession();
  const { data, error, reload } = useData<Overview>("/overview");
  const library = (id: string) => libraries.data?.find((b) => b.id === id)?.name;
  if (error) return <Notice error={error} retry={reload} />;
  if (!data) return <Busy />;
  const cards = [
    { name: "知识库", n: data.base_count, Icon: LibraryBig, href: "/library" },
    { name: "文档", n: data.document_count, Icon: Files, href: "/documents" },
    { name: "对话", n: data.conversation_count, Icon: MessagesSquare, href: "/chat" },
  ];
  return (
    <>
      <div className="welcome" onPointerMove={driftPlane} onPointerLeave={resetPlane}>
        <div className="panorama">
          <Landscape />
        </div>
        <div className="welcome-copy">
          <h1 className="truncate">你好，{nameOf(user)}</h1>
          <p>
            {data.document_count ? "今天想从文档中了解什么？" : "把常用的资料放在一起，随时向文档提问。"}
          </p>
          <Link
            className="btn primary"
            href={data.document_count ? "/chat" : data.base_count ? "/documents" : "/library?new=1"}
          >
            {data.document_count ? <MessagesSquare /> : <Plus />}
            {data.document_count ? "开始提问" : data.base_count ? "上传文档" : "新建知识库"}
          </Link>
        </div>
      </div>
      <div className="stats">
        {cards.map(({ name, n, Icon, href }) => (
          <Link href={href} className="panel" key={href}>
            <span className="symbol">
              <Icon />
            </span>
            <div>
              <small>{name}</small>
              <strong>{n}</strong>
            </div>
            <ArrowUpRight size={18} />
          </Link>
        ))}
      </div>
      <Activity data={data} />
      <div className="recents">
        <section className="panel">
          <header>
            <h2>最近对话</h2>
            <Link href="/chat">
              全部对话
              <ArrowRight />
            </Link>
          </header>
          {data.recent_conversations.map((t) => (
            <Link
              key={t.id}
              className="list-item"
              href={`/chat?base=${t.knowledge_base_id}&thread=${t.id}`}
            >
              <MiniIcon chat />
              <span className="truncate">
                <strong>{t.title}</strong>
                <small>{library(t.knowledge_base_id)}</small>
              </span>
              <small>{dateOf(t.updated_at)}</small>
            </Link>
          ))}
          {!data.conversation_count && (
            <Empty icon={MessagesSquare} title="暂无对话">
              <p>向文档提问后，最近对话会出现在这里。</p>
            </Empty>
          )}
        </section>
        <section className="panel">
          <header>
            <h2>最近文档</h2>
            <Link href="/documents">
              管理文档
              <ArrowRight />
            </Link>
          </header>
          {data.recent_documents.map((d) => (
            <Link
              key={d.id}
              className="list-item"
              href={`/documents?base=${d.knowledge_base_id}&doc=${d.id}`}
            >
              <MiniIcon name={d.filename} />
              <span className="truncate">
                <strong>{d.filename}</strong>
                <small>{library(d.knowledge_base_id)}</small>
              </span>
              <Status status={d.status} task={d.task} />
            </Link>
          ))}
          {!data.document_count && (
            <Empty icon={Files} title="暂无文档">
              <p>上传第一份文档，开始积累知识。</p>
            </Empty>
          )}
        </section>
      </div>
    </>
  );
}
