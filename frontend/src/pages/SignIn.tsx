import { useState, type FormEvent } from "react";
import { describeError } from "../api/client";
import { useSession } from "../auth/session";
import { Avatar } from "../components/Layout";
import { InfoIcon, LockIcon, UsersIcon } from "../components/icons";

export function SignIn() {
  const { info, personas, signInAsPersona, signInWithToken } = useSession();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [token, setTokenValue] = useState("");

  async function run(key: string, action: () => Promise<void>) {
    setBusy(key);
    setError(null);
    try {
      await action();
    } catch (e) {
      setError(describeError(e));
    } finally {
      setBusy(null);
    }
  }

  function submitToken(e: FormEvent) {
    e.preventDefault();
    if (token.trim()) void run("token", () => signInWithToken(token));
  }

  return (
    <div className="signin">
      <div className="signin-box">
        <div className="signin-hero">
          <img src="/favicon.svg" alt="" />
          <h1>Enterprise Knowledge Assistant</h1>
          <p>
            Ask questions about company policies and get answers grounded in the documents you are allowed to read,
            with every claim linked to its source.
          </p>
        </div>

        {info?.demo_auth_enabled ? (
          <>
            <div className="notice">
              <UsersIcon />
              <span>
                Pick a persona. Access is enforced per document: ask <em>"How much does the Business plan cost?"</em> as
                Carol (sales) and then as Bob (finance) to see the same question answered differently.
              </span>
            </div>
            <div className="persona-grid">
              {personas.map((p) => (
                <button
                  key={p.id}
                  className="card persona-card"
                  disabled={busy !== null}
                  onClick={() => void run(p.id, () => signInAsPersona(p.id))}
                >
                  <div className="row">
                    <Avatar id={p.id} name={p.name} size={40} />
                    <div>
                      <strong>{p.name}</strong>
                      <div className="small faint">{p.title}</div>
                    </div>
                    <span className="spacer" />
                    {busy === p.id && <span className="spinner" />}
                  </div>
                  <p>{p.description}</p>
                  <div className="row">
                    {p.roles.map((r) => (
                      <span key={r} className="badge badge-accent">{r}</span>
                    ))}
                    {p.groups.map((g) => (
                      <span key={g} className="badge"><LockIcon width={11} height={11} /> {g}</span>
                    ))}
                  </div>
                </button>
              ))}
            </div>
          </>
        ) : (
          <form className="card card-pad" onSubmit={submitToken} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <div className="notice">
              <InfoIcon />
              <span>
                This deployment uses your organization's identity provider. Paste an access token (for local
                development: <code>python scripts/create_token.py --roles editor</code>).
              </span>
            </div>
            <label className="field">
              Access token
              <textarea className="textarea mono" rows={3} value={token} onChange={(e) => setTokenValue(e.target.value)} />
            </label>
            <div className="row">
              <button className="btn btn-primary" type="submit" disabled={!token.trim() || busy !== null}>
                {busy === "token" && <span className="spinner" />} Sign in
              </button>
            </div>
          </form>
        )}

        {error && <div className="notice notice-danger">{error}</div>}
      </div>
    </div>
  );
}
