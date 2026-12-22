import { useCallback, useEffect, useMemo, useState } from "react";

export type User = {
  id: string;
  email: string;
  display_name: string | null;
  created_at: string;
  generation?: string;
};
export type Base = { id: string; name: string; description: string | null; updated_at: string };
export type Doc = {
  id: string;
  filename: string;
  knowledge_base_id: string;
  size_bytes: number;
  task: "queued" | "parsing" | "indexing" | "retry_wait" | "failed" | "cancelled" | "completed" | null;
  indexed_chunks: number;
  retry_count: number;
  status: "ready" | "processing" | "failed";
  error_message: string | null;
  page_count: number;
  ocr_pages: number[];
  chunk_count: number;
  created_at: string;
};
export type Scope = { task: "ask" | "compare"; ids: string[] };
export const isPdf = (name: string) => name.toLowerCase().endsWith(".pdf");
export const isImage = (name: string) => /\.(png|jpe?g)$/i.test(name);
export const unitOf = (name: string) => isPdf(name) ? "页" : "段";
export const scopeName = (s: Scope) => s.task === "compare" ? "对比分析" : "联合问答";
export const scopeFiles = (s: Scope, docs: Doc[]) =>
  s.ids.map((id) => docs.find((d) => d.id === id)?.filename ?? "文档不可用").join("、");
export type Chunk = { id: string; page_number: number; chunk_index: number; content: string };
export type Thread = {
  pinned: boolean;
  id: string;
  knowledge_base_id: string;
  title: string;
  updated_at: string;
  message_count: number;
};
export type Source = {
  filename: string;
  page_number: number;
  text: string;
  chunk_id: string;
  document_id: string;
};
export type Entry = {
  id: string; knowledge_base_id: string; body: string; updated_at: string; version: number;
  message_id: string | null; question: string | null; conversation_id: string | null;
  document_id: string | null; filename: string | null; page: number | null; quote: string | null;
};
export type Message = {
  bookmark_id: string | null;
  conversation_id: string;
  position: number;
  feedback: "helpful" | "unhelpful" | null;
  mode: ChatMode | null;
  scope: Scope | null;
  document_id: string | null;
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: Source[];
  answered: boolean | null;
};
export type Overview = {
  bookmarks: number;
  notes: number;
  daily_questions: number[];
  base_count: number;
  document_count: number;
  conversation_count: number;
  recent_conversations: Thread[];
  recent_documents: Doc[];
};
export const bases = "/knowledge-bases";
export const kb = (id: string) => bases + "/" + id;
export const nameOf = (user: User) => user.display_name || user.email.split("@")[0];
const dateFormat = new Intl.DateTimeFormat("zh-CN", { year: "numeric", month: "short", day: "numeric" });
export const dateOf = (s: string) => dateFormat.format(new Date(s));
export const sizeOf = (n: number) =>
  n >= 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.ceil(n / 1024)) + " KB";
export const problem = (e: unknown) => (e instanceof Error ? e.message : "操作失败，请重试。");

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public remaining?: number,
  ) {
    super(message);
  }
}
function errorText(code: number, path: string, detail?: unknown) {
  if (detail === "Selection does not match source") return "选文与本页提取的文字不一致，请缩短选文再试。";
  if (detail === "Generation model changed") return "回答模型已更换，请刷新页面后再发送。";
  if (detail === "DeepSeek account balance is insufficient") return "DeepSeek 账户余额不足，请检查 API 余额。";
  if (detail === "DeepSeek rejected the API key" || detail === "DeepSeek API key is missing or invalid")
    return "DeepSeek 密钥无效或未配置，请检查后端设置。";
  if (detail === "DeepSeek rate limit exceeded") return "DeepSeek 请求过于频繁，请稍后再试。";
  if (detail === "DeepSeek service unavailable") return "DeepSeek 服务暂不可用，请稍后再试。";
  if (code === 401) return path === "/auth/login" ? "邮箱或密码不正确。" : "登录已过期，请重新登录。";
  if (code === 404) return "这项内容已删除或你没有访问权限。";
  if (code === 409 && typeof detail === "object" && detail && "code" in detail && detail.code === "duplicate"
      && "filename" in detail && typeof detail.filename === "string")
    return "相同内容已存在于「" + detail.filename + "」，无需重复上传。";
  if (code === 409)
    return path === "/auth/register" ? "此邮箱已注册，请直接登录。" : "内容已发生变化，请刷新后重试。";
  if (code === 413) return "文件大小不能超过 10 MB。";
  if (code === 415) return "请检查文件格式，支持 PDF、DOCX、TXT、Markdown 和 PNG/JPEG 图片。";
  if (code === 422)
    return path.split("?")[0].endsWith("documents")
      ? "无法读取文字。请检查文件是否损坏、加密或仅含图片，文本可另存为 UTF-8。"
      : path === "/auth/register"
        ? "请检查邮箱格式和密码长度。"
        : "输入内容不符合要求，请检查后重试。";
  if (code === 504) return "处理超时，请稍后重试。";
  if (code >= 500) return "暂时无法连接服务，请检查后端和模型是否已启动。";
  return "操作失败，请稍后重试。";
}
async function request(path: string, init: RequestInit = {}) {
  let response: Response;
  try {
    response = await fetch("/gateway" + path, {
      ...init,
      headers: { "X-DocPilot": "web", ...init.headers },
      cache: "no-store",
    });
  } catch (e) {
    if (init.signal?.aborted) throw e;
    throw Error("无法连接服务器，请检查网络后重试。");
  }
  if (!response.ok) {
    if (
      response.status === 401 &&
      path !== "/auth/login" &&
      !(path === "/auth/me" && init.method === "GET")
    )
      window.dispatchEvent(new Event("docpilot:expired"));
    const detail = await response.json().catch(() => null);
    throw new ApiError(response.status, errorText(response.status, path, detail?.detail), detail?.detail?.remaining);
  }
  return response;
}
export async function api<T>(
  path: string,
  method = "GET",
  data?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const raw = data instanceof FormData || data instanceof URLSearchParams;
  const response = await request(path, {
    method,
    signal,
    headers: raw || data === undefined ? {} : { "Content-Type": "application/json" },
    body: raw ? data : JSON.stringify(data),
  });
  return response.status === 204 ? (undefined as T) : response.json();
}
async function listAll<T>(path: string, signal: AbortSignal) {
  const rows: T[] = [];
  for (;;) {
    const batch = await api<T[]>(path + (path.includes("?") ? "&" : "?") + "limit=100&offset=" + rows.length, "GET", undefined, signal);
    rows.push(...batch);
    if (batch.length < 100) return rows;
  }
}
export function useData<T>(path: string | null, all = false) {
  const [version, setVersion] = useState(0);
  const [value, setValue] = useState<{ path: string; data?: T; error?: string; version: number }>();
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    const { signal } = controller;
    const loading = all ? (listAll(path, signal) as Promise<T>) : api<T>(path, "GET", undefined, signal);
    loading.then(
      (data) => {
        if (!signal.aborted) setValue({ path, data, version });
      },
      (e) => {
        if (!signal.aborted) setValue({ path, error: problem(e), version });
      },
    );
    return () => controller.abort();
  }, [path, version, all]);
  const current = value?.path === path ? value : undefined;
  const reload = useCallback(() => setVersion((v) => v + 1), []);
  const replace = useCallback((data: T) => {
    setValue((prior) => prior && prior.path === path && prior.version === version
      ? { ...prior, data } : prior);
  }, [path, version]);
  return useMemo(() => ({
    data: current?.data,
    error: current?.error,
    loading: !!path && current?.version !== version,
    reload, replace,
  }), [current, path, version, reload, replace]);
}

export async function indexBase(id: string, signal: AbortSignal, report: (n: number) => void) {
  let remaining: number;
  do {
    const result = await api<{ remaining: number }>(kb(id) + "/index", "POST", undefined, signal);
    remaining = result.remaining;
    report(remaining);
  } while (remaining > 0);
}

export type Passage = Pick<Source, "chunk_id" | "text" | "page_number"> & { topic: string };
export type Digest = {
  readable_pages: number;
  overview: string;
  outline: { title: string; page_number: number }[];
  points: Passage[];
  questions: string[];
};
export type Synthesis = { summary: string; questions: string[] };
export async function readImage(path: string, signal: AbortSignal) {
  const response = await request(path + "/image", { signal });
  return response.blob();
}

export async function readPDF(path: string, signal: AbortSignal) {
  const response = await request(path + "/pdf", { signal });
  return new Uint8Array(await response.arrayBuffer());
}

export type ChatMode = "auto" | "chat";

export type TurnRequest = {
  question: string;
  replay_from?: string;
} & (
  | { mode: "chat"; document_id?: never; scope?: never }
  | { mode: "auto"; document_id?: string; scope?: never }
  | { mode: "auto"; document_id?: never; scope: Scope }
);

export async function stream(
  path: string,
  turn: TurnRequest,
  signal: AbortSignal,
  append: (fragment: string) => void,
  generation: string,
) {
  const response = await request(path + "/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-DocPilot-Model": generation },
    body: JSON.stringify(turn),
    signal,
  });
  if (!response.body || !response.headers.get("content-type")?.includes("text/event-stream"))
    throw Error("无法读取回答，请刷新对话。");
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) throw Error("连接已断开，请刷新历史记录后重试。");
      buffer += value;
      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = frames.pop() || "";
      for (const frame of frames) {
        const lines = frame.split(/\r?\n/);
        const event = lines
          .find((l) => l.startsWith("event:"))
          ?.slice(6)
          .trim();
        const raw = lines
          .filter((l) => l.startsWith("data:"))
          .map((l) => l.slice(5))
          .join("\n");
        if (!raw) continue;
        const payload = JSON.parse(raw);
        if (event === "delta") append(payload.text);
        if (event === "done") return payload as { question: Message; answer: Message };
        if (event === "error") throw new ApiError(payload.status, errorText(payload.status, path, payload.detail));
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}
