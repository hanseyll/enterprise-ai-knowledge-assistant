import { useCallback, useEffect, useRef, useState, type DragEvent } from "react";
import { api, describeError } from "../api/client";
import type { DocumentOut, Visibility } from "../api/types";
import { useSession } from "../auth/session";
import { StatusBadge, VisibilityBadge } from "../components/badges";
import { DocumentDrawer } from "../components/DocumentDrawer";
import { InfoIcon, RefreshIcon, TrashIcon, UploadIcon } from "../components/icons";
import { formatBytes, formatDate, uploadPolicy } from "../lib/format";

const ACCEPT = ".pdf,.docx,.txt,.md,.markdown";
const POLL_MS = 1500;

function UploadPanel({ onUploaded }: { onUploaded: (d: DocumentOut) => void }) {
  const { info } = useSession();
  const [over, setOver] = useState(false);
  const [visibility, setVisibility] = useState<Visibility>("tenant");
  const [groups, setGroups] = useState("");
  const [tags, setTags] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const maxBytes = (info?.max_upload_mb ?? 20) * 1024 * 1024;

  async function upload(files: FileList | null) {
    if (!files?.length) return;
    setBusy(true);
    setMessage(null);
    const split = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);
    let ok = 0;
    const errors: string[] = [];
    for (const file of Array.from(files)) {
      if (file.size > maxBytes) {
        errors.push(`${file.name}: larger than ${info?.max_upload_mb} MB`);
        continue;
      }
      try {
        const effective: Visibility = info?.uploads_private ? "private" : visibility;
        onUploaded(await api.upload(file, { visibility: effective, groups: effective === "restricted" ? split(groups) : [], tags: split(tags) }));
        ok++;
      } catch (e) {
        errors.push(`${file.name}: ${describeError(e)}`);
      }
    }
    setBusy(false);
    if (input.current) input.current.value = "";
    setMessage(errors.length ? { kind: "error", text: errors.join(" · ") } : { kind: "ok", text: `${ok} file${ok === 1 ? "" : "s"} uploaded. Ingestion runs in the background.` });
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setOver(false);
    void upload(e.dataTransfer.files);
  }

  return (
    <div className="card card-pad">
      <div className="upload-grid">
        <div
          className={`dropzone${over ? " over" : ""}`}
          role="button"
          tabIndex={0}
          onClick={() => input.current?.click()}
          onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && input.current?.click()}
          onDragOver={(e) => {
            e.preventDefault();
            setOver(true);
          }}
          onDragLeave={() => setOver(false)}
          onDrop={onDrop}
          aria-busy={busy}
        >
          {busy ? <span className="spinner" /> : <UploadIcon />}
          <strong>{busy ? "Uploading…" : "Drop files here or choose files"}</strong>
          <span className="small">PDF, DOCX, TXT or Markdown · up to {info?.max_upload_mb ?? 20} MB</span>
          <input ref={input} type="file" accept={ACCEPT} multiple hidden onChange={(e) => void upload(e.target.files)} />
        </div>
        <div className="upload-fields">
          {info?.uploads_private ? (
            <div className="notice small" role="note">
              <span>
                <strong>Private to you.</strong> {uploadPolicy(info)}
              </span>
            </div>
          ) : (
            <label className="field">
              Who can read it
              <select className="select" value={visibility} onChange={(e) => setVisibility(e.target.value as Visibility)}>
                <option value="tenant">Everyone in the organization</option>
                <option value="restricted">Only specific groups</option>
                <option value="private">Only me</option>
              </select>
            </label>
          )}
          {!info?.uploads_private && visibility === "restricted" && (
            <label className="field">
              Groups (comma-separated)
              <input className="input" value={groups} onChange={(e) => setGroups(e.target.value)} placeholder="sales, finance" />
            </label>
          )}
          <label className="field">
            Tags (optional)
            <input className="input" value={tags} onChange={(e) => setTags(e.target.value)} placeholder="policy, hr" />
          </label>
        </div>
      </div>
      {message && (
        <div className={`notice ${message.kind === "error" ? "notice-danger" : ""} small`} role="status" style={{ marginTop: 16 }}>
          {message.text}
        </div>
      )}
    </div>
  );
}

export function Documents() {
  const { me, info, persona } = useSession();
  const [docs, setDocs] = useState<DocumentOut[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setDocs((await api.documents()).items);
      setError(null);
    } catch (e) {
      setError(describeError(e));
    }
  }, []);

  // Reload when the persona changes: the visible set depends on who asks.
  useEffect(() => {
    setDocs(null);
    void load();
  }, [load, me?.user_id]);

  const inFlight = docs?.some((d) => d.status === "pending" || d.status === "processing") ?? false;
  useEffect(() => {
    if (!inFlight) return;
    const timer = window.setInterval(() => void load(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [inFlight, load]);

  const canManage = (d: DocumentOut) => !!me && (me.roles.includes("admin") || (me.can_upload && d.owner_id === me.user_id));

  async function act(d: DocumentOut, action: "delete" | "reprocess") {
    if (action === "delete" && !window.confirm(`Delete "${d.title}"? Its chunks are removed from search immediately.`)) return;
    setBusyId(d.id);
    try {
      if (action === "delete") await api.deleteDocument(d.id);
      else await api.reprocess(d.id);
      await load();
    } catch (e) {
      setError(describeError(e));
    } finally {
      setBusyId(null);
    }
  }

  const canUpload = !!me?.can_upload && !!info?.uploads_enabled;

  return (
    <div className="content">
      <div className="page">
        <div className="page-head">
          <div>
            <h1>Catalogue</h1>
            <p>
              {docs ? `${docs.length} documents ${persona?.name ?? me?.user_id} can read.` : "Loading the catalogue…"} A
              restricted document never reaches the model for anyone outside its groups.
            </p>
          </div>
          <button className="btn" onClick={() => void load()}>
            <RefreshIcon /> Refresh
          </button>
        </div>

        {canUpload ? (
          <UploadPanel onUploaded={(d) => setDocs((cur) => [d, ...(cur ?? []).filter((x) => x.id !== d.id)])} />
        ) : (
          <div className="notice">
            <InfoIcon />
            <span>
              {!info?.uploads_enabled
                ? "Uploads are disabled on this deployment. You can still explore and query the sample documents."
                : "This persona is read-only. Switch to an editor (Alice) to upload documents."}
            </span>
          </div>
        )}

        {error && <div className="notice notice-danger">{error}</div>}

        <div className="table-wrap">
          {docs === null ? (
            <div className="empty"><span className="spinner" /></div>
          ) : docs.length === 0 ? (
            <div className="empty"><strong>No documents yet</strong><span>Nothing here is readable by {persona?.name ?? "this user"}. Upload a file or switch persona.</span></div>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Document</th>
                  <th>Status</th>
                  <th>Access</th>
                  <th className="num">Chunks</th>
                  <th className="num">Size</th>
                  <th>Updated</th>
                  <th aria-label="Actions" />
                </tr>
              </thead>
              <tbody>
                {docs.map((d) => (
                  <tr key={d.id} aria-selected={selected === d.id} onClick={() => setSelected(d.id)}>
                    <td>
                      <div className="doc-title">{d.title}</div>
                      <div className="doc-file mono">{d.filename}</div>
                    </td>
                    <td title={d.error ?? undefined}>
                      <StatusBadge status={d.status} />
                      {d.status === "failed" && d.error && <div className="doc-error">{d.error}</div>}
                    </td>
                    <td><VisibilityBadge doc={d} /></td>
                    <td className="num">{d.chunk_count}</td>
                    <td className="num">{formatBytes(d.size_bytes)}</td>
                    <td className="small muted">{formatDate(d.updated_at)}</td>
                    <td onClick={(e) => e.stopPropagation()}>
                      {canManage(d) && (
                        <div className="row" style={{ flexWrap: "nowrap", gap: 4, justifyContent: "flex-end" }}>
                          <button className="btn btn-ghost btn-sm" title="Re-ingest" aria-label={`Re-ingest ${d.title}`} disabled={busyId === d.id} onClick={() => void act(d, "reprocess")}>
                            <RefreshIcon />
                          </button>
                          <button className="btn btn-ghost btn-sm btn-danger" title="Delete" aria-label={`Delete ${d.title}`} disabled={busyId === d.id} onClick={() => void act(d, "delete")}>
                            <TrashIcon />
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
      {selected && <DocumentDrawer documentId={selected} onClose={() => setSelected(null)} />}
    </div>
  );
}
