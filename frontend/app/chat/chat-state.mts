import type { ChatMode, Message, Scope, Source, TurnRequest } from "../lib/api";

export const overviewQuestion = "对比所选文档的主要异同";

export type TurnContext = {
  mode: ChatMode;
  documentId?: string;
  scope?: Scope;
};

export type Replay = TurnContext & {
  id: string;
  value: string;
  edit: boolean;
  legacy: boolean;
};

// An untouched selector inherits the last question's scope. Explicitly leaving
// multi-document mode clears it, even if history is reloaded afterwards.
export function activeScope(mode: ChatMode, choice?: Scope | null, previous?: Scope | null) {
  if (mode === "chat") return undefined;
  return (choice === undefined ? previous : choice) ?? undefined;
}

export function scopeText(text: string, next?: Scope) {
  if (next?.task === "compare") return text.trim() ? text : overviewQuestion;
  return text === overviewQuestion ? "" : text;
}

export function createReplay(original: Message, edit: boolean, current: TurnContext): Replay {
  const mode = original.mode ?? current.mode;
  const scope = original.mode ? original.scope : current.scope;
  const documentId = original.mode ? original.document_id : current.documentId;
  return {
    id: original.id, value: original.content, edit, mode, legacy: !original.mode,
    scope: mode === "auto" ? scope ?? undefined : undefined,
    documentId: mode === "auto" && !scope ? documentId ?? undefined : undefined,
  };
}

export function turnRequest(text: string, current: TurnContext, replay?: Replay): TurnRequest {
  const { mode, scope, documentId } = replay ?? current;
  const question = (replay?.value ?? text).trim();
  const body = replay ? { question, replay_from: replay.id } : { question };
  if (mode === "chat") return { ...body, mode };
  return scope ? { ...body, mode, scope } : { ...body, mode, document_id: documentId };
}

export function mergeMessages(history: Message[] | undefined, saved: Message[]) {
  if (!history?.length) return saved;
  if (!saved.length) return history;
  const known = new Set(history.map((m) => m.id));
  return [...history, ...saved.filter((m) => !known.has(m.id))];
}

export function groupCitations(citations: Source[], scope?: Scope) {
  return scope
    ? scope.ids.map((id) => citations.filter((c) => c.document_id === id)).filter((group) => group.length)
    : citations.map((c) => [c]);
}

export function questionIdeas(mode: ChatMode, scope: Scope | undefined, questions: string[] | undefined, hasMessages: boolean) {
  const chat = mode === "chat";
  const compare = scope?.task === "compare";
  const suggestions = chat
    ? ["你是什么模型？", "帮我拟一份读书计划"]
    : scope ? (compare ? [overviewQuestion] : ["这些文档分别有哪些要求？", "有哪些共同的注意事项？"])
    : questions?.slice(0, 3) ?? ["有哪些需要注意的事项？"];
  const ideas = [...new Set([
    ...(hasMessages && !compare ? chat ? ["换一个角度解释一下。", "可以给我举个例子吗？"] :
      ["具体有哪些限制条件？", "还有哪些例外情况？"] : []),
    ...suggestions,
    ...(chat ? ["帮我把这段话改得更简洁。", "把下面的内容整理成行动清单。", "帮我写一封简短的邮件。"]
      : compare ? ["各份文档的适用对象有什么区别？", "对比各份文档中的时间要求。", "不同版本的费用标准有什么差异？"]
      : ["有哪些关键时间节点？", "具体的办理流程是什么？", "有哪些常见问题？"]),
  ])].slice(0, 6);
  return { suggestions, ideas };
}
