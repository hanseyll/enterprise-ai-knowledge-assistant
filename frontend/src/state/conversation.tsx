import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from "react";
import { api, describeError } from "../api/client";
import type { QueryResponse, RetrievalParams } from "../api/types";

export interface Asker {
  id: string;
  name: string;
  title: string;
}

export interface Turn {
  id: number;
  question: string;
  askedBy: Asker;
  params: RetrievalParams;
  status: "pending" | "done" | "error";
  response?: QueryResponse;
  error?: string;
}

interface ConversationState {
  turns: Turn[];
  busy: boolean;
  ask: (question: string, askedBy: Asker, params: RetrievalParams) => Promise<void>;
  clear: () => void;
}

const ConversationContext = createContext<ConversationState | null>(null);

/** Lives above the router so the conversation survives navigation and persona switches:
 * each turn remembers who asked, which is how the UI shows access control at work. */
export function ConversationProvider({ children }: { children: ReactNode }) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const nextId = useRef(1);

  const ask = useCallback(async (question: string, askedBy: Asker, params: RetrievalParams) => {
    const id = nextId.current++;
    setTurns((t) => [...t, { id, question, askedBy, params, status: "pending" }]);
    const update = (patch: Partial<Turn>) => setTurns((t) => t.map((x) => (x.id === id ? { ...x, ...patch } : x)));
    try {
      update({ status: "done", response: await api.query(question, params) });
    } catch (e) {
      update({ status: "error", error: describeError(e) });
    }
  }, []);

  const clear = useCallback(() => setTurns([]), []);
  const busy = turns.some((t) => t.status === "pending");
  const value = useMemo(() => ({ turns, busy, ask, clear }), [turns, busy, ask, clear]);
  return <ConversationContext.Provider value={value}>{children}</ConversationContext.Provider>;
}

export function useConversation(): ConversationState {
  const value = useContext(ConversationContext);
  if (!value) throw new Error("useConversation must be used inside <ConversationProvider>");
  return value;
}
