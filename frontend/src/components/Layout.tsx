import { useEffect, useRef, useState, type ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { describeError } from "../api/client";
import { useSession } from "../auth/session";
import { initials } from "../lib/format";
import { ChartIcon, ChatIcon, ChevronIcon, DocsIcon, LogoutIcon, SearchIcon } from "./icons";

const NAV = [
  { to: "/", label: "Ask", icon: ChatIcon, end: true },
  { to: "/documents", label: "Catalogue", icon: DocsIcon, end: false },
  { to: "/search", label: "Search lab", icon: SearchIcon, end: false },
  { to: "/usage", label: "Ledger", icon: ChartIcon, end: false },
];

export function Avatar({ id, name, size }: { id: string; name: string; size?: number }) {
  const style = size ? { width: size, height: size, fontSize: size * 0.36 } : undefined;
  return (
    <span className={`avatar avatar-${id}`} style={style} aria-hidden="true">
      {initials(name)}
    </span>
  );
}

function PersonaSwitcher() {
  const { me, persona, personas, signInAsPersona, signOut } = useSession();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === "Escape" : !ref.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);

  if (!me) return null;
  const name = persona?.name ?? me.user_id;
  const subtitle = persona?.title ?? `${me.roles.join(", ")}${me.groups.length ? ` · ${me.groups.join(", ")}` : ""}`;

  async function switchTo(id: string) {
    setBusy(id);
    setError(null);
    try {
      await signInAsPersona(id);
      setOpen(false);
    } catch (e) {
      setError(describeError(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="persona-switch" ref={ref}>
      <button className="persona-btn" onClick={() => setOpen((v) => !v)} aria-haspopup="menu" aria-expanded={open}>
        <Avatar id={persona?.id ?? "custom"} name={name} />
        <span className="persona-meta">
          <strong>{name}</strong>
          <span>{subtitle}</span>
        </span>
        <ChevronIcon width={16} height={16} />
      </button>
      {open && (
        <div className="menu" role="menu">
          {personas.length > 0 && (
            <>
              <div className="menu-label">Switch persona. Each one can read different documents.</div>
              {personas.map((p) => (
                <button
                  key={p.id}
                  className="menu-item"
                  role="menuitem"
                  aria-current={p.id === persona?.id}
                  disabled={busy !== null}
                  onClick={() => void switchTo(p.id)}
                >
                  <Avatar id={p.id} name={p.name} />
                  <span>
                    <strong>{p.name}</strong> <span className="faint small">{p.title}</span>
                    <p>{p.description}</p>
                  </span>
                  {busy === p.id && <span className="spinner" />}
                </button>
              ))}
              <div className="menu-sep" />
            </>
          )}
          {error && <div className="notice notice-danger small">{error}</div>}
          <button className="menu-item" role="menuitem" onClick={signOut}>
            <LogoutIcon width={18} height={18} /> Sign out
          </button>
        </div>
      )}
    </div>
  );
}

export function Layout({ children }: { children: ReactNode }) {
  const { info, me, persona } = useSession();
  return (
    <div className="shell">
      <aside className="spine">
        <NavLink to="/" className="mark">
          Knowledge Assistant
          <i>Answers you can check against the page</i>
        </NavLink>
        <nav className="nav" aria-label="Main">
          {NAV.map(({ to, label, icon: IconCmp, end }) => (
            <NavLink key={to} to={to} end={end} className={({ isActive }) => (isActive ? "active" : undefined)} aria-label={label}>
              <IconCmp />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>
        <div className="spine-foot">
          {me && (
            <div>
              Reading as
              <span className="reader-name">{persona?.name ?? me.user_id}</span>
              <div className="index-card">
                {me.roles.join(", ")}
                {me.groups.length > 0 && <> · {me.groups.join(", ")}</>}
                <br />
                {me.can_upload ? "can add documents" : "read only"}
              </div>
            </div>
          )}
          {info && (
            <dl>
              <dt>Chat model</dt>
              <dd>{info.chat_model}</dd>
              <dt>Embeddings</dt>
              <dd>{info.embedding_model}</dd>
            </dl>
          )}
          <div className="links">
            <a href="/docs" target="_blank" rel="noreferrer">API docs</a>
            <a href="https://github.com/hanseyll/enterprise-ai-knowledge-assistant" target="_blank" rel="noreferrer">
              Source code
            </a>
          </div>
        </div>
      </aside>
      <div className="main">
        <header className="topbar">
          <div className="row">
            {info?.offline_providers ? (
              <span className="badge badge-warn" title="Answers come from deterministic offline stand-ins, not an LLM">
                Offline models
              </span>
            ) : (
              info && <span>Answers by <span className="mono">{info.chat_model}</span></span>
            )}
          </div>
          <PersonaSwitcher />
        </header>
        {children}
      </div>
    </div>
  );
}
