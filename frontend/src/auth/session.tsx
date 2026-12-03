import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, setToken, setUnauthorizedHandler } from "../api/client";
import type { Me, Persona, ServiceInfo } from "../api/types";

// sessionStorage, not localStorage: the token dies with the tab and is not shared across tabs.
const STORAGE_KEY = "knowledge-assistant.session";
// Every demo sign-in is a new identity on the server, so the tab keeps one token per persona:
// switching back to a persona returns to the same identity and its private uploads.
const PERSONA_TOKENS_KEY = "knowledge-assistant.persona-tokens";

type PersonaTokens = Record<string, { token: string; expiresAt: number }>;

function readPersonaTokens(): PersonaTokens {
  try {
    return JSON.parse(sessionStorage.getItem(PERSONA_TOKENS_KEY) ?? "{}") as PersonaTokens;
  } catch {
    return {};
  }
}

interface StoredSession {
  token: string;
  personaId: string | null;
  expiresAt: number;
}

interface SessionState {
  info: ServiceInfo | null;
  personas: Persona[];
  me: Me | null;
  persona: Persona | null;
  loading: boolean;
  error: string | null;
  signInAsPersona: (personaId: string) => Promise<void>;
  signInWithToken: (token: string) => Promise<void>;
  signOut: () => void;
}

const SessionContext = createContext<SessionState | null>(null);

function readStored(): StoredSession | null {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as StoredSession;
    return parsed.expiresAt > Date.now() ? parsed : null;
  } catch {
    return null;
  }
}

function decodeExpiry(token: string): number {
  // Only used to schedule the return to sign-in; the server still verifies every request.
  try {
    const payload = JSON.parse(atob(token.split(".")[1]!.replace(/-/g, "+").replace(/_/g, "/"))) as { exp?: number };
    return payload.exp ? payload.exp * 1000 : Date.now() + 3_600_000;
  } catch {
    return Date.now() + 3_600_000;
  }
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const [info, setInfo] = useState<ServiceInfo | null>(null);
  const [personas, setPersonas] = useState<Persona[]>([]);
  const [me, setMe] = useState<Me | null>(null);
  const [personaId, setPersonaId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const signOut = useCallback(() => {
    sessionStorage.removeItem(STORAGE_KEY);
    sessionStorage.removeItem(PERSONA_TOKENS_KEY);
    setToken(null);
    setMe(null);
    setPersonaId(null);
  }, []);

  const establish = useCallback(async (token: string, persona: string | null, expiresAt: number) => {
    setToken(token);
    const identity = await api.me();
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify({ token, personaId: persona, expiresAt } satisfies StoredSession));
    setMe(identity);
    setPersonaId(persona);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(signOut);
    let cancelled = false;
    (async () => {
      try {
        const serviceInfo = await api.info();
        if (cancelled) return;
        setInfo(serviceInfo);
        if (serviceInfo.demo_auth_enabled) setPersonas(await api.personas());
        const stored = readStored();
        if (stored) await establish(stored.token, stored.personaId, stored.expiresAt).catch(signOut);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Cannot reach the server");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
      setUnauthorizedHandler(null);
    };
  }, [establish, signOut]);

  // Return to sign-in when the token expires while the tab is open.
  useEffect(() => {
    const stored = readStored();
    if (!me || !stored) return;
    const timer = window.setTimeout(signOut, Math.max(0, stored.expiresAt - Date.now()));
    return () => window.clearTimeout(timer);
  }, [me, signOut]);

  const signInAsPersona = useCallback(
    async (id: string) => {
      const cached = readPersonaTokens()[id];
      if (cached && cached.expiresAt - Date.now() > 60_000) {
        try {
          await establish(cached.token, id, cached.expiresAt);
          return;
        } catch {
          // Rejected (e.g. the server's secret changed): fall through to a fresh token.
        }
      }
      const issued = await api.demoToken(id);
      const expiresAt = Date.now() + issued.expires_in * 1000;
      await establish(issued.access_token, id, expiresAt);
      sessionStorage.setItem(
        PERSONA_TOKENS_KEY,
        JSON.stringify({ ...readPersonaTokens(), [id]: { token: issued.access_token, expiresAt } } satisfies PersonaTokens),
      );
    },
    [establish],
  );

  const signInWithToken = useCallback(
    async (token: string) => {
      try {
        await establish(token.trim(), null, decodeExpiry(token.trim()));
      } catch (e) {
        signOut();
        throw e;
      }
    },
    [establish, signOut],
  );

  const value = useMemo<SessionState>(
    () => ({
      info,
      personas,
      me,
      persona: personas.find((p) => p.id === personaId) ?? null,
      loading,
      error,
      signInAsPersona,
      signInWithToken,
      signOut,
    }),
    [info, personas, me, personaId, loading, error, signInAsPersona, signInWithToken, signOut],
  );

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionState {
  const value = useContext(SessionContext);
  if (!value) throw new Error("useSession must be used inside <SessionProvider>");
  return value;
}
