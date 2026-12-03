import type { DocumentOut, DocumentStatus } from "../api/types";
import { LockIcon, UserIcon, UsersIcon } from "./icons";

const STATUS: Record<DocumentStatus, { label: string; pulse: boolean }> = {
  pending: { label: "Queued", pulse: true },
  processing: { label: "Processing", pulse: true },
  ready: { label: "Ready", pulse: false },
  failed: { label: "Failed", pulse: false },
};

export function StatusBadge({ status }: { status: DocumentStatus }) {
  const s = STATUS[status];
  return (
    <span className={`status status-${status}`}>
      <span className={`dot${s.pulse ? " dot-pulse" : ""}`} />
      {s.label}
    </span>
  );
}

/** Restricted documents get a stamp, like a library card; the others a quiet label. */
export function VisibilityBadge({ doc }: { doc: Pick<DocumentOut, "visibility" | "allowed_groups"> }) {
  if (doc.visibility === "restricted") {
    return (
      <span className="stamp" title="Only members of these groups (and the owner) can read it">
        <LockIcon /> Restricted · {doc.allowed_groups.join(", ") || "groups"}
      </span>
    );
  }
  if (doc.visibility === "private") {
    return (
      <span className="access" title="Only the owner can read it">
        <UserIcon /> Private
      </span>
    );
  }
  return (
    <span className="access" title="Everyone in the organization can read it">
      <UsersIcon /> Everyone
    </span>
  );
}
