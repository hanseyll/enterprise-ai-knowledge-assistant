import { useEffect, useRef, useState } from "react";
import { ApiError, api, describeError } from "../api/client";
import type { ChunkOut, DocumentOut } from "../api/types";
import { formatBytes, formatDate, pages } from "../lib/format";
import { CloseIcon } from "./icons";
import { VisibilityBadge } from "./badges";

interface Props {
  documentId: string;
  highlightChunkId?: string;
  onClose: () => void;
}

/** Side panel with a document's metadata and all its chunks; optionally scrolls to one. */
export function DocumentDrawer({ documentId, highlightChunkId, onClose }: Props) {
  const [doc, setDoc] = useState<DocumentOut | null>(null);
  const [chunks, setChunks] = useState<ChunkOut[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const highlightRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let cancelled = false;
    setDoc(null);
    setChunks(null);
    setError(null);
    Promise.all([api.document(documentId), api.chunks(documentId)])
      .then(([d, c]) => {
        if (cancelled) return;
        setDoc(d);
        setChunks(c);
      })
      .catch((e: unknown) => {
        if (cancelled) return;
        // 404 covers both "deleted" and "not visible to you": the API never reveals which.
        setError(
          e instanceof ApiError && e.status === 404
            ? "This document is not available to the current user. It is restricted to other groups or was deleted."
            : describeError(e),
        );
      });
    return () => {
      cancelled = true;
    };
  }, [documentId]);

  useEffect(() => {
    highlightRef.current?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [chunks, highlightChunkId]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <>
      <div className="drawer-backdrop" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-modal="true" aria-label="Document details">
        <div className="drawer-head">
          <div>
            <h2>{doc?.title ?? (error ? "Document unavailable" : "Loading…")}</h2>
            {doc && (
              <div className="row small faint" style={{ marginTop: 6 }}>
                <span className="mono">{doc.filename}</span>
                <span>{formatBytes(doc.size_bytes)}</span>
                <VisibilityBadge doc={doc} />
              </div>
            )}
          </div>
          <button className="btn btn-ghost btn-sm" onClick={onClose} aria-label="Close">
            <CloseIcon />
          </button>
        </div>
        <div className="drawer-body">
          {error && <div className="notice notice-danger">{error}</div>}
          {doc && (
            <div className="small muted">
              {doc.chunk_count} chunks · embedded with <span className="mono">{doc.embedding_model ?? "–"}</span>
              {doc.processed_at && <> · processed {formatDate(doc.processed_at)}</>}
            </div>
          )}
          {!chunks && !error && (
            <div className="row muted">
              <span className="spinner" /> Loading chunks…
            </div>
          )}
          {chunks?.map((c) => {
            const highlighted = c.id === highlightChunkId;
            return (
              <div key={c.id} ref={highlighted ? highlightRef : undefined} className={`chunk${highlighted ? " highlight" : ""}`}>
                <div className="chunk-head">
                  <span className="badge">#{c.chunk_index}</span>
                  {c.heading && <strong>{c.heading}</strong>}
                  {pages(c.page_start, c.page_end) && <span>{pages(c.page_start, c.page_end)}</span>}
                  <span className="spacer" />
                  <span>{c.token_count} tokens</span>
                  {highlighted && <span className="badge badge-accent">cited</span>}
                </div>
                {c.content}
              </div>
            );
          })}
        </div>
      </aside>
    </>
  );
}
