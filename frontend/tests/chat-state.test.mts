import assert from "node:assert/strict";
import { test } from "node:test";
import type { Message, Scope, Source } from "../app/lib/api";
import {
  activeScope, createReplay, groupCitations, mergeMessages,
  overviewQuestion, questionIdeas, scopeText, turnRequest,
} from "../app/chat/chat-state.mts";

const compare: Scope = { task: "compare", ids: ["b", "a"] };
const ask: Scope = { task: "ask", ids: ["a", "b"] };
const single = { mode: "auto", documentId: "a" } as const;

function message(id: string, changes: Partial<Message> = {}): Message {
  return {
    id, role: "user", content: "原问题", mode: "auto", document_id: null, scope: null,
    conversation_id: "thread", position: 1, citations: [], answered: null,
    feedback: null, bookmark_id: null, ...changes,
  };
}

function citation(document_id: string, page_number: number): Source {
  return { document_id, page_number, filename: document_id, text: "原文", chunk_id: document_id + page_number };
}

test("文档问答默认继承上次范围，主动退出后不再继承", () => {
  assert.equal(activeScope("auto", undefined, compare), compare);
  assert.equal(activeScope("auto", ask, compare), ask);
  assert.equal(activeScope("auto", null, compare), undefined);
  assert.equal(activeScope("chat", ask, compare), undefined);
});

test("自由聊天即使保留了阅读器和多文档选择，也不发送文档信息", () => {
  const turn = turnRequest("  你好  ", { mode: "chat", scope: ask, documentId: "a" });
  assert.deepEqual(turn, { mode: "chat", question: "你好" });
});

test("多文档范围优先于阅读器中的单篇文档", () => {
  assert.deepEqual(turnRequest("问题", { ...single, scope: ask }), { mode: "auto", question: "问题", scope: ask });
  assert.deepEqual(turnRequest("问题", single), { mode: "auto", question: "问题", document_id: "a" });
});

test("编辑并重发沿用原来的单篇文档，保留原消息 ID", () => {
  const replay = createReplay(message("q1", { document_id: "b" }), true, single);
  assert.equal(replay.edit, true);
  assert.equal(replay.legacy, false);
  assert.deepEqual(turnRequest("草稿", { mode: "chat" }, { ...replay, value: " 新问题 " }), {
    question: "新问题", mode: "auto", document_id: "b", replay_from: "q1",
  });
});

test("重新生成沿用原始对比顺序，原先未限定文档的问题也不受当前选择影响", () => {
  const replay = createReplay(message("q2", { scope: compare }), false, single);
  assert.deepEqual(turnRequest("", single, replay), {
    question: "原问题", mode: "auto", scope: compare, replay_from: "q2",
  });
  const unscoped = createReplay(message("q3"), false, single);
  assert.equal(unscoped.documentId, undefined);
  assert.equal(unscoped.scope, undefined);
});

test("重发自由聊天不会继承当前文档", () => {
  const replay = createReplay(message("q4", { mode: "chat" }), false, single);
  assert.deepEqual(turnRequest("", single, replay), { question: "原问题", mode: "chat", replay_from: "q4" });
});

test("只有未记录模式的旧消息使用当前范围并显示旧消息提示", () => {
  const old = message("old", { mode: null });
  const replay = createReplay(old, true, { ...single, scope: ask });
  assert.equal(replay.legacy, true);
  assert.equal(replay.scope, ask);
  assert.equal(replay.documentId, undefined);
  assert.equal(createReplay(old, false, single).documentId, "a");
  assert.equal(createReplay(old, false, { mode: "chat" }).mode, "chat");
});

test("对比默认问题只填入空草稿，退出时保留自定义问题", () => {
  assert.equal(scopeText("  ", compare), overviewQuestion);
  assert.equal(scopeText("手写问题", compare), "手写问题");
  assert.equal(scopeText(overviewQuestion, ask), "");
  assert.equal(scopeText("手写问题"), "手写问题");
});

test("历史刷新按 ID 去重，保留服务端反馈与尚未同步的新消息", () => {
  const history = [message("1", { feedback: "helpful" })];
  const saved = [message("1"), message("2", { role: "assistant" })];
  assert.deepEqual(mergeMessages(history, saved), [history[0], saved[1]]);
  assert.equal(mergeMessages(undefined, saved), saved);
  assert.equal(mergeMessages(history, []), history);
  assert.equal(history.length, 1);
  assert.equal(saved.length, 2);
});

test("对比引用按所选文档顺序分组，普通问答保持逐条引用", () => {
  const [a, b, c] = [citation("a", 1), citation("b", 2), citation("a", 3)];
  assert.deepEqual(groupCitations([a, b, c], compare), [[b], [a, c]]);
  assert.deepEqual(groupCitations([a], compare), [[a]]);
  assert.deepEqual(groupCitations([a, b, c]), [[a], [b], [c]]);
});

test("文档灵感去重且最多六条，自由聊天和对比不展示单篇文档推荐", () => {
  const questions = ["具体有哪些限制条件？", "问题二", "问题三", "问题四"];
  const { ideas, suggestions } = questionIdeas("auto", undefined, questions, true);
  assert.deepEqual(suggestions, questions.slice(0, 3));
  assert.equal(ideas.length, 6);
  assert.equal(new Set(ideas).size, 6);
  assert.deepEqual(questionIdeas("auto", compare, questions, true).suggestions, [overviewQuestion]);
  assert.ok(!questionIdeas("chat", undefined, questions, false).ideas.includes("问题二"));
});
