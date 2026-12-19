"use client";
import { useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Plus, Search, FolderOpen, Pencil, Trash2, MessagesSquare, ArrowRight } from "lucide-react";
import { useSession, Protected } from "../ui/workspace";
import { Busy, Notice, Empty, Modal, Confirm } from "../ui/common";
import { api, bases, kb, problem, dateOf, type Base } from "../lib/api";

export default function Page() {
  return (
    <Protected>
      <Library />
    </Protected>
  );
}

function Library() {
  const {
    libraries: { data, error, reload },
  } = useSession();
  const router = useRouter(),
    params = useSearchParams();
  const [query, setQuery] = useState(""),
    [editing, edit] = useState<Base | null>(),
    [deleting, remove] = useState<Base>();
  const filtered = data?.filter((b) =>
    (b.name + " " + (b.description || "")).toLowerCase().includes(query.trim().toLowerCase()),
  );
  const creating = params.get("new") === "1";
  function close() {
    edit(undefined);
    if (creating) router.replace("/library");
  }
  return (
    <>
      <header className="heading">
        <h1>知识库</h1>
        <button className="btn primary" onClick={() => edit(null)}>
          <Plus />
          新建知识库
        </button>
      </header>
      {!!data?.length && (
        <label className="searchbox">
          <Search size={18} />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="搜索名称或描述"
            aria-label="搜索知识库"
          />
        </label>
      )}
      {error ? (
        <Notice error={error} retry={reload} />
      ) : !data ? (
        <Busy />
      ) : !data.length ? (
        <div className="panel">
          <Empty title="创建第一个知识库">
            <p>按项目或主题整理资料，每个知识库都有独立的文档和对话。</p>
            <button className="textbtn" onClick={() => edit(null)}>
              立即创建
              <ArrowRight size={16} />
            </button>
          </Empty>
        </div>
      ) : !filtered?.length ? (
        <Empty title="没有匹配的知识库">
          <button className="textbtn" onClick={() => setQuery("")}>
            清空搜索
          </button>
        </Empty>
      ) : (
        <div className="libraries">
          {filtered.map((b, i) => (
            <article className="panel base-card" key={b.id}>
              <div className="row between">
                <span className={"symbol hue" + (i % 3)}>
                  <FolderOpen size={23} />
                </span>
                <div>
                  <button
                    className="icon"
                    title="编辑知识库"
                    aria-label={"编辑 " + b.name}
                    onClick={() => edit(b)}
                  >
                    <Pencil />
                  </button>
                  <button
                    className="icon delete"
                    title="删除知识库"
                    aria-label={"删除 " + b.name}
                    onClick={() => remove(b)}
                  >
                    <Trash2 />
                  </button>
                </div>
              </div>
              <Link href={"/documents?base=" + b.id}>
                <h2 title={b.name} className="truncate">
                  {b.name}
                </h2>
                <p>{b.description || "暂无描述"}</p>
              </Link>
              <small>更新于 {dateOf(b.updated_at)}</small>
              <div className="row between">
                <Link className="textbtn" href={"/documents?base=" + b.id}>
                  管理文档
                  <ArrowRight size={16} />
                </Link>
                <Link className="textbtn" href={"/chat?base=" + b.id}>
                  <MessagesSquare size={16} />
                  提问
                </Link>
              </div>
            </article>
          ))}
        </div>
      )}
      {(editing !== undefined || creating) && (
        <Editor
          current={editing}
          close={close}
          saved={() => {
            setQuery("");
            reload();
            close();
          }}
        />
      )}
      {deleting && (
        <Confirm
          title="删除知识库？"
          description={`「${deleting.name}」中的所有文档、对话、历史引用、收藏和笔记将一起删除，且无法恢复。`}
          close={() => remove(undefined)}
          remove={async () => {
            await api(kb(deleting.id), "DELETE");
            reload();
          }}
        />
      )}
    </>
  );
}
function Editor({
  current,
  close,
  saved,
}: {
  current?: Base | null;
  close: () => void;
  saved: () => void;
}) {
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget),
      name = String(form.get("name")).trim(),
      description = String(form.get("description")).trim() || null;
    if (!name) {
      setError("请输入知识库名称。");
      return;
    }
    setBusy(true);
    try {
      await api(current ? kb(current.id) : bases, current ? "PATCH" : "POST", { name, description });
      saved();
    } catch (e) {
      setBusy(false);
      setError(problem(e));
    }
  }
  return (
    <Modal title={current ? "编辑知识库" : "新建知识库"} close={close} locked={busy}>
      <form onSubmit={submit}>
        <label className="field">
          知识库名称
          <input
            name="name"
            defaultValue={current?.name}
            maxLength={100}
            placeholder="例如，团队手册"
            required
          />
        </label>
        <label className="field">
          描述 <small>选填</small>
          <textarea
            name="description"
            rows={4}
            maxLength={2000}
            defaultValue={current?.description || ""}
            placeholder="这个知识库包含哪些内容？"
          />
        </label>
        <Notice error={error} />
        <div className="actions">
          <button type="button" onClick={close} className="btn" disabled={busy}>
            取消
          </button>
          <button className="btn primary" disabled={busy}>
            {busy ? "正在保存…" : current ? "保存更改" : "创建知识库"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
