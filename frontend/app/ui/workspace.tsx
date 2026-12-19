"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Suspense, startTransition, createContext, useContext, useEffect, useState, type CSSProperties, type ReactNode } from "react";
import {
  PanelsTopLeft,
  LibraryBig,
  Files,
  MessagesSquare,
  NotebookPen,
  Settings2,
  LogOut,
  Menu,
  X,
  ChevronRight,
  PanelLeftClose,
  PanelLeftOpen,
  Search,
} from "lucide-react";
import { api, ApiError, nameOf, problem, useData, type User, type Base, bases } from "../lib/api";
import { Brand, Busy, Notice } from "./common";
import { QuickOpen } from "./quick-open";

type Session = {
  user: User;
  update: (user: User) => void;
  libraries: ReturnType<typeof useData<Base[]>>;
  logout: () => void;
};
const Context = createContext<Session | null>(null);
export function useSession() {
  return useContext(Context)!;
}
export function Protected({ children }: { children: ReactNode }) {
  return useContext(Context) ? <Suspense fallback={<Busy />}>{children}</Suspense> : null;
}
const links = [
  { name: "工作台", url: "/", Icon: PanelsTopLeft },
  { name: "知识库", url: "/library", Icon: LibraryBig },
  { name: "文档管理", url: "/documents", Icon: Files },
  { name: "智能问答", url: "/chat", Icon: MessagesSquare },
  { name: "收藏与笔记", url: "/notebook", Icon: NotebookPen },
  { name: "个人设置", url: "/settings", Icon: Settings2 },
];
export default function Workspace({ children }: { children: ReactNode }) {
  const path = usePathname();
  if (path === "/login" || path === "/register") return children;
  return <PrivateArea>{children}</PrivateArea>;
}
function PrivateArea({ children }: { children: ReactNode }) {
  const path = usePathname(),
    router = useRouter();
  const [user, update] = useState<User>(),
    [error, setError] = useState(""),
    [open, setOpen] = useState(false);
  const libraries = useData<Base[]>(user ? bases : null, true);
  const [quick, setQuick] = useState(false);
  const [compact, collapse] = useState(false);
  const [preferredWidth, setPreferredWidth] = useState<number>();
  const [viewport, setViewport] = useState(0);
  const [dragging, setDragging] = useState(false);
  const maxWidth = Math.max(200, Math.min(340, viewport - 600));
  const railWidth = Math.min(preferredWidth ?? (viewport <= 1100 ? 200 : 234), maxWidth);
  function resizeRail(width?: number) {
    const next = width === undefined ? undefined : Math.max(200, Math.min(maxWidth, Math.round(width)));
    setPreferredWidth(next);
    try {
      if (next === undefined) localStorage.removeItem("docpilot:railWidth");
      else localStorage.setItem("docpilot:railWidth", String(next));
    } catch { /* Session only. */ }
  }
  const [visit, refreshVisit] = useState(0);
  function navigate(url: string) {
    setQuick(false);
    if (url === window.location.pathname + window.location.search) return;
    startTransition(() => {
      // A jump within /chat must not carry the previous reader, scope or draft over.
      if (path === "/chat" && url.split("?")[0] === path) refreshVisit((v) => v + 1);
      router.push(url);
    });
  }
  function toggleRail() {
    collapse(!compact);
    try { localStorage.setItem("docpilot:compact", compact ? "0" : "1"); } catch { /* Session only. */ }
  }
  useEffect(() => {
    const controller = new AbortController();
    const expire = () => window.location.replace("/login");
    const sync = () => window.location.reload();
    const escape = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k" && !e.isComposing) {
        if (e.repeat || document.querySelector("dialog[open]")) return;
        e.preventDefault();
        setOpen(false);
        setQuick(true);
      }
    };
    const measure = () => setViewport(window.innerWidth);
    window.addEventListener("resize", measure);
    const channel = new BroadcastChannel("docpilot:session");
    channel.onmessage = sync;
    window.addEventListener("docpilot:expired", expire);
    document.addEventListener("keydown", escape);
    api<User>("/auth/me", "GET", undefined, controller.signal).then((profile) => {
      try { collapse(localStorage.getItem("docpilot:compact") === "1"); } catch { /* Optional preference. */ }
      measure();
      try {
        const width = Number(localStorage.getItem("docpilot:railWidth"));
        if (width >= 200 && width <= 340) setPreferredWidth(width);
      } catch { /* Optional preference. */ }
      update(profile);
    }, (e) => {
      if (controller.signal.aborted) return;
      if (e instanceof ApiError && e.status === 401) router.replace("/login");
      else setError(problem(e));
    });
    return () => {
      window.removeEventListener("resize", measure);
      controller.abort();
      channel.close();
      window.removeEventListener("docpilot:expired", expire);
      document.removeEventListener("keydown", escape);
    };
  }, [router]);
  async function logout() {
    try {
      await api("/auth/logout", "POST");
      new BroadcastChannel("docpilot:session").postMessage("logout");
      window.location.replace("/login");
    } catch (e) {
      setError(problem(e));
    }
  }
  if (!user)
    return (
      <div className="splash">
        <Brand />
        {children}
        {error ? (
          <Notice error={error} retry={() => window.location.reload()} />
        ) : (
          <Busy label="正在打开工作台…" />
        )}
      </div>
    );
  const current = links.find((l) => l.url === path);
  return (
    <Context value={{ user, update, libraries, logout }}>
      <div className={"workspace" + (open ? " open" : "") + (compact ? " compact" : "") + (dragging ? " resizing" : "")}
        style={{ "--expanded-rail": railWidth + "px" } as CSSProperties}>
        <header className="mobilebar">
          <button className="icon" onClick={() => setOpen(true)} aria-label="展开菜单">
            <Menu />
          </button>
          <Brand />
          <button className="icon mobile-find" aria-label="快速打开" onClick={() => setQuick(true)}><Search /></button>
          <Link href="/settings" className="avatar" aria-label="个人设置">
            {nameOf(user)[0]}
          </Link>
        </header>
        {open && <button className="scrim" onClick={() => setOpen(false)} aria-label="关闭侧边栏" />}
        <div className="rail-controls">
            <button className="icon rail-toggle" aria-label={compact ? "展开侧边栏" : "收起侧边栏"}
              title={compact ? "展开侧边栏" : "收起侧边栏"} aria-controls="main-rail" aria-expanded={!compact} onClick={toggleRail}>
              {compact ? <PanelLeftOpen /> : <PanelLeftClose />}
            </button>
          {!compact && <div className="rail-grip" role="separator" tabIndex={0}
            aria-label="调整侧边栏宽度" aria-controls="main-rail" aria-orientation="vertical"
            aria-valuemin={200} aria-valuemax={maxWidth} aria-valuenow={railWidth}
            title="拖动或按左右方向键调整宽度，双击或按 Enter 恢复默认"
            onPointerDown={(e) => {
              if (!e.isPrimary || e.button !== 0) return;
              e.currentTarget.setPointerCapture(e.pointerId);
              setDragging(true);
            }}
            onPointerMove={(e) => {
              if (e.currentTarget.hasPointerCapture(e.pointerId) && e.buttons === 1) resizeRail(e.clientX);
            }}
            onLostPointerCapture={() => setDragging(false)}
            onDoubleClick={() => resizeRail()}
            onKeyDown={(e) => {
              if (e.key === "ArrowLeft") resizeRail(railWidth - 10);
              else if (e.key === "ArrowRight") resizeRail(railWidth + 10);
              else if (e.key === "Home") resizeRail(200);
              else if (e.key === "End") resizeRail(maxWidth);
              else if (e.key === "Enter") resizeRail();
              else return;
              e.preventDefault();
            }}
          />}
        </div>
        <aside className="rail" id="main-rail">
          <div className="row between">
            <Link href="/" aria-label="DocPilot" onClick={() => setOpen(false)}>
              <Brand />
            </Link>
            <button className="icon mobile" onClick={() => setOpen(false)} aria-label="收起菜单">
              <X />
            </button>
          </div>
          <nav>
            {links.map(({ name, url, Icon }) => (
              <Link
                key={url}
                aria-label={name}
                title={compact ? name : undefined}
                href={url}
                aria-current={url === path ? "page" : undefined}
                onClick={() => setOpen(false)}
              >
                <Icon />
                <span>{name}</span>
              </Link>
            ))}
          </nav>
          <div className="rail-bottom">
            <Link href="/settings" className="profile" title="个人设置" aria-label="我的资料" onClick={() => setOpen(false)}>
              <span className="avatar">{nameOf(user)[0]}</span>
              <span className="truncate">
                <strong>{nameOf(user)}</strong>
                <small>{user.email}</small>
              </span>
            </Link>
            <button className="icon" title="退出登录" aria-label="退出登录" onClick={logout}>
              <LogOut />
            </button>
          </div>
        </aside>
        <main className="work-main">
          <div className="topbar">
            <span>个人空间</span>
            <ChevronRight size={14} />
            <b>{current?.name}</b>
            <button className="quick-trigger" aria-label="快速打开" aria-keyshortcuts="Control+k Meta+k"
              onClick={() => setQuick(true)}><Search size={16} />快速打开<kbd>Ctrl K</kbd>
            </button>
          </div>
          <Notice error={error} />
          <div key={path + visit} className={path === "/chat" ? "chat-body" : "content"}>{children}</div>
        </main>
        {quick && <QuickOpen pages={links} libraries={libraries.data ?? []} navigate={navigate} close={() => setQuick(false)} />}
      </div>
    </Context>
  );
}
