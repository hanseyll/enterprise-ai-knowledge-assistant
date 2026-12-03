import { useState, type FormEvent } from "react";
import { describeError } from "../api/client";
import { useSession } from "../auth/session";
import { InfoIcon } from "../components/icons";

// The one restricted document in the sample corpus (app/demo.py, RESTRICTED_SEED_DOCUMENTS).
const PRICE_LIST = { title: "Product Pricing 2026", group: "sales" };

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
        <header className="title-page">
          <span className="label">Knowledge Assistant</span>
          <h1>Answers you can check against the page</h1>
          <p>
            Ask about company policies. Every answer comes only from documents you are allowed to read, and every claim
            carries a note that points to the passage it came from.
          </p>
        </header>

        {info?.demo_auth_enabled ? (
          <>
            <section className="signin-section" aria-labelledby="choose">
              <h2 id="choose">Choose who you are</h2>
              <p>
                Access is enforced per document. Ask <em>"How much does the Business plan cost?"</em> as Carol, then as
                Bob: the same question gets a different answer.
              </p>
              <div className="persona-grid">
                {personas.map((p) => (
                  <button
                    key={p.id}
                    className="card persona-card"
                    disabled={busy !== null}
                    onClick={() => void run(p.id, () => signInAsPersona(p.id))}
                  >
                    <span className="name">{p.name}</span>
                    <span className="title">{p.title}</span>
                    <p>{p.description}</p>
                    <span className="call">
                      <span>
                        {p.roles.join(", ")}
                        {p.groups.length > 0 && ` · ${p.groups.join(", ")}`}
                      </span>
                      {busy === p.id ? <span className="spinner" /> : <span>Sign in</span>}
                    </span>
                  </button>
                ))}
              </div>
            </section>

            <section className="signin-section" aria-labelledby="who-reads">
              <h2 id="who-reads">Who can read what</h2>
              <div className="table-wrap">
                <table className="access-table">
                  <thead>
                    <tr>
                      <th scope="col">Persona</th>
                      <th scope="col">Company policies and guides</th>
                      <th scope="col">{PRICE_LIST.title} ({PRICE_LIST.group} only)</th>
                      <th scope="col">Can add documents</th>
                    </tr>
                  </thead>
                  <tbody>
                    {personas.map((p) => (
                      <tr key={p.id} style={{ cursor: "default" }}>
                        <td>{p.name}</td>
                        <td className="yes">Yes</td>
                        {p.groups.includes(PRICE_LIST.group) ? <td className="yes">Yes</td> : <td className="no">No</td>}
                        {p.roles.includes("editor") || p.roles.includes("admin") ? <td className="yes">Yes</td> : <td className="no">No</td>}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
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

        {error && <div className="notice notice-danger" role="status">{error}</div>}
      </div>
    </div>
  );
}
