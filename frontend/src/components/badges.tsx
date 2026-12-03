import type { DocumentOut, DocumentStatus } from "../api/types";
import { LockIcon, UserIcon, UsersIcon } from "./icons";

const STATUS: Record<DocumentStatus, { label: string; cls: string; pulse: boolean }> = {
  pending: { label: "Queued", cls: "badge-info", pulse: true },
  processing: { label: "Processing", cls: "badge-info", pulse: true },
  ready: { label: "Ready", cls: "badge-ok", pulse: false },
  failed: { label: "Failed", cls: "badge-danger", pulse: false },
};

export function StatusBadge({ status }: { status: DocumentStatus }) {
  const s = STATUS[status];
  return (
    <span className={`badge ${s.cls}`}>
      <span className={`dot${s.pulse ? " dot-pulse" : ""}`} />
      {s.label}
    </span>
  );
}

export function VisibilityBadge({ doc }: { doc: Pick<DocumentOut, "visibility" | "allowed_groups"> }) {
  if (doc.visibility === "restricted") {
    return (
      <span className="badge badge-warn" title="Only members of these groups (and the owner) can read it">
        <LockIcon width={11} height={11} /> {doc.allowed_groups.join(", ") || "restricted"}
      </span>
    );
  }
  if (doc.visibility === "private") {
    return (
      <span className="badge" title="Only the owner can read it">
        <UserIcon width={11} height={11} /> private
      </span>
    );
  }
  return (
    <span className="badge" title="Everyone in the organization can read it">
      <UsersIcon width={11} height={11} /> everyone
    </span>
  );
}
