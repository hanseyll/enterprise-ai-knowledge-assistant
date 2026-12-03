"""End-to-end demo against a running API: upload the sample corpus, wait for ingestion,
ask questions (including one the corpus cannot answer and one blocked by ACL), show usage.

    python scripts/demo.py --base-url http://localhost:8000
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import get_settings  # noqa: E402
from app.core.security import create_access_token  # noqa: E402

QUESTIONS = [
    "How many vacation days do full-time employees get, and how many can be carried over?",
    "Who has to approve an expense of 2,500 USD?",
    "What must I do if my laptop is stolen?",
    "What is the company's policy on bringing pets to the office?",
]


def headers(user: str, roles: list[str], groups: list[str] | None = None) -> dict[str, str]:
    token = create_access_token(
        get_settings(), user_id=user, tenant_id="acme", roles=roles, groups=groups or []
    )
    return {"Authorization": f"Bearer {token}"}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--base-url", default="http://localhost:8000")
    args = p.parse_args()
    editor = headers("alice", ["editor"])
    viewer = headers("carol", ["viewer"])
    with httpx.Client(base_url=args.base_url, timeout=60) as client:
        print("health:", client.get("/health/ready").json())
        ids = []
        for path in sorted((ROOT / "data" / "sample_corpus").iterdir()):
            restricted = path.name == "product_pricing_2026.md"
            r = client.post(
                "/v1/documents",
                headers=editor,
                files={"file": (path.name, path.read_bytes())},
                data={"visibility": "restricted", "allowed_groups": "sales"} if restricted else {},
            )
            if r.status_code == 409:
                ids.append(r.json()["error"]["existing_document_id"])
            else:
                r.raise_for_status()
                ids.append(r.json()["id"])
        print(f"uploaded {len(ids)} documents; waiting for ingestion...")
        for _ in range(60):
            states = [
                client.get(f"/v1/documents/{i}", headers=editor).json()["status"] for i in ids
            ]
            if all(s in ("ready", "failed") for s in states):
                break
            time.sleep(1)
        print("statuses:", {s: states.count(s) for s in set(states)})

        for question in QUESTIONS:
            r = client.post("/v1/query", headers=viewer, json={"question": question})
            r.raise_for_status()
            body = r.json()
            print(f"\nQ: {question}\nA: {body['answer']}")
            for c in body["citations"]:
                print(f"   [{c['source_id']}] {c['document_title']} (pages {c['page_start']})")
            print(
                f"   insufficient_evidence={body['insufficient_evidence']} "
                f"tokens={body['usage']['total_tokens']} cost=${body['usage']['cost_usd']} "
                f"latency={body['latency_ms']['total']}ms"
            )

        q = {"question": "How much does the Business plan cost per user?"}
        for who, h in [
            ("viewer without 'sales' group", viewer),
            ("sales member", headers("dan", ["viewer"], ["sales"])),
        ]:
            body = client.post("/v1/query", headers=h, json=q).json()
            print(
                f"\nACL check as {who}: "
                f"insufficient_evidence={body['insufficient_evidence']} -> {body['answer'][:90]}"
            )
        print(
            "\nusage:",
            client.get("/v1/usage?scope=me", headers=viewer).json()["total_queries"],
            "queries logged for carol",
        )


if __name__ == "__main__":
    main()
