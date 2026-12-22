import { useState } from "react";
import {
  ArrowUp, BookOpen, CornerDownLeft, FileText, Lightbulb, MessagesSquare, Square, Undo2,
} from "lucide-react";
import type { Doc, Scope } from "../lib/api";
import { Modal } from "../ui/common";
import { overviewQuestion, scopeText } from "./chat-state.mts";
import type { Reading } from "./reader";
import { ScopePicker } from "./scope-picker";
import type { ChatDraft } from "./use-chat-draft";
import type { useChatTurn } from "./use-chat-turn";

export type Insertion = { was: string; now: string };

export function ChatComposer({
  draft, turn, docs, selected, scope, missing, ideas, insertion, remember, fillQuestion, showReader,
}: {
  draft: ChatDraft;
  turn: Pick<ReturnType<typeof useChatTurn>, "busy" | "send" | "stop" | "model" | "generation">;
  docs: Doc[];
  selected?: Doc;
  scope?: Scope;
  missing: boolean;
  ideas: string[];
  insertion?: Insertion;
  remember: (change?: Insertion) => void;
  fillQuestion: (question: string) => void;
  showReader: (next: Reading) => void;
}) {
  const { text, setText, mode, setMode, input, selectScope } = draft;
  const { busy, send, stop, model, generation } = turn;
  const chat = mode === "chat";
  const compare = scope?.task === "compare";
  const [inspire, setInspire] = useState(false);

  function applyScope(next?: Scope) {
    selectScope(next ?? null);
    setText(scopeText(text, next));
    requestAnimationFrame(() => input.current?.focus());
  }

  return (
    <>
      {inspire && <Modal title="提问灵感" close={() => setInspire(false)}>
        <div className="prompt-list">
          <p>{chat ? "自由聊天" : compare ? "对比分析" : scope ? "联合问答" : "文档问答"} · 选择后可继续编辑，确认后再发送。</p>
          {ideas.map((idea) => <button key={idea} onClick={() => { fillQuestion(idea); setInspire(false); }}>
            <Lightbulb size={16} /><span>{idea}</span><CornerDownLeft size={15} />
          </button>)}
        </div>
      </Modal>}
      {!chat && !scope && selected && <button className="scope-label" onClick={() => showReader({ id: selected.id })}>
        <FileText size={14} /><span className="truncate">只问这份文档 · {selected.filename}</span>
      </button>}
      <div className="chat-options">
        <div className="chat-modes" role="group" aria-label="回答模式">
          {([["auto", "文档问答", BookOpen], ["chat", "自由聊天", MessagesSquare]] as const).map(
            ([id, name, Icon]) => (
              <button
                type="button"
                key={id}
                aria-pressed={mode === id}
                disabled={busy}
                onClick={() => {
                  if (id === "chat" && compare && text === overviewQuestion) setText("");
                  setMode(id);
                  input.current?.focus();
                }}
              >
                <Icon size={15} aria-hidden="true" />
                {name}
              </button>
            ),
          )}
        </div>
        {!chat && (!!docs.length || scope) && <ScopePicker docs={docs} active={scope} selected={selected}
          busy={busy} cloud={generation !== "local"} change={applyScope} />}
        <span className="chat-model" aria-label={compare ? "本地对比" : "当前模型 " + model}>
          {compare ? "本地对比" : model}
        </span>
      </div>
      <form className="composer" onSubmit={send}>
        <textarea
          ref={input}
          rows={2}
          maxLength={600}
          placeholder={chat ? "发消息，不读取知识库文档…" : scope ? (compare ? "想对比哪些指标？" : "向所选文档提问…")
            : selected ? "向这份文档提问…" : "向知识库提问…"}
          aria-label={chat ? "自由聊天消息" : "向知识库提问"}
          value={text}
          readOnly={busy}
          onChange={(e) => { remember(undefined); setText(e.target.value); }}
          onKeyDown={(e) => {
            if (e.altKey && e.key === "/" && !e.nativeEvent.isComposing && !busy && (chat || docs.length)) {
              e.preventDefault();
              setInspire(true);
            }
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              e.currentTarget.form?.requestSubmit();
            }
          }}
        />
        <div className="row between">
          <div className="compose-actions">
            {(chat || !!docs.length) && <button className="ideas-trigger" title="提问灵感 (Alt + /)"
              aria-keyshortcuts="Alt+/" type="button" disabled={busy} onClick={() => setInspire(true)}>
              <Lightbulb size={15} />提问灵感
            </button>}
            {insertion && insertion.now === text && !busy && <button type="button" className="undo-fill"
              aria-label="撤销填入" title="撤销填入" onClick={() => {
                setText(insertion.was);
                remember(undefined);
                input.current?.focus();
              }}><Undo2 size={15} /></button>}
            <small className={text.length > 550 ? "near-limit" : ""}>
              {text.length}/600 <span className="wide"> · Enter 发送，Shift + Enter 换行</span>
            </small>
          </div>
          {busy ? (
            <button
              key="stop"
              className="send"
              type="button"
              aria-label="停止生成"
              onClick={stop}
            >
              <Square size={15} fill="currentColor" />
            </button>
          ) : (
            <button
              key="send"
              className="send"
              aria-label="发送问题"
              disabled={!text.trim() || missing}
            >
              <ArrowUp size={21} />
            </button>
          )}
        </div>
      </form>
      <small>
        {compare ? "仅在本机提取和对比原文，不调用云端模型。" : generation === "local"
          ? chat ? "在本地生成回答，不读取文档。" : "在本地处理，请核对引用原文。"
          : chat
            ? "本条消息和最近两轮连续聊天会发送给 DeepSeek，不读取文档。"
            : "文档问答会将问题、相关追问和检索片段发送给 DeepSeek，请核对引用原文。"}
      </small>
    </>
  );
}
