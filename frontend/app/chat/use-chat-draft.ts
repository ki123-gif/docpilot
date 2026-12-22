import { useCallback, useRef, useState } from "react";
import type { ChatMode, Scope } from "../lib/api";

// The reader and composer share a draft. A thread change resets it even
// when the room stays mounted for the same knowledge base.
export function useChatDraft() {
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const input = useRef<HTMLTextAreaElement>(null);
  const [mode, setMode] = useState<ChatMode>("auto");
  const [choice, selectScope] = useState<Scope | null>();
  const reset = useCallback(() => {
    selectScope(undefined);
    setText("");
    setSending(false);
    setMode("auto");
  }, []);
  return { text, setText, sending, setSending, input, mode, setMode, choice, selectScope, reset };
}

export type ChatDraft = ReturnType<typeof useChatDraft>;
