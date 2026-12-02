"""Reversibly archive seeded demonstration records.

Keeps every organization, user, membership, role, group, document, access
policy, chunk and evaluation dataset/case. Moves only *demonstration* output —
seeded audit events, conversations, retrieval events, authorization decisions
and evaluation runs — into ``archived_demo_records`` so the testing dashboard
starts from a clean, honest baseline.

Examples
--------
    python -m scripts.reset_demo_data --dry-run
    python -m scripts.reset_demo_data --apply
    python -m scripts.reset_demo_data --list
    python -m scripts.reset_demo_data --restore <batch-id>
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402

from app.db.session import admin_transaction  # noqa: E402
from app.services.devtest import (  # noqa: E402
    ARCHIVE_ORDER,
    archive_demo_data,
    list_batches,
    restore_batch,
)


def _counts(session) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table, extra in ARCHIVE_ORDER:
        where = extra
        if table == "evaluation_results":
            where = "TRUE"
        value = session.execute(text(f"SELECT count(*) FROM {table} WHERE {where}")).scalar_one()
        counts[table] = int(value)
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description="Reversible demonstration-data reset")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true", help="show what would be archived")
    group.add_argument("--apply", action="store_true", help="archive the demonstration rows")
    group.add_argument("--list", action="store_true", help="list reset batches")
    group.add_argument("--restore", metavar="BATCH_ID", help="restore an archived batch")
    parser.add_argument(
        "--include-application-audit",
        action="store_true",
        help="also archive APPLICATION audit rows (clean baseline; still reversible)",
    )
    args = parser.parse_args()

    if args.list:
        with admin_transaction() as session:
            print(json.dumps(list_batches(session), indent=2))
        return 0

    if args.restore:
        with admin_transaction() as session:
            batch = session.execute(
                text("SELECT id, restored_at FROM demo_reset_batches WHERE id = :id"),
                {"id": uuid.UUID(args.restore)},
            ).mappings().first()
            if batch is None:
                print(f"No batch {args.restore}", file=sys.stderr)
                return 2
            restored = restore_batch(session, uuid.UUID(args.restore))
        print(json.dumps({"batch_id": args.restore, "restored": restored}, indent=2))
        return 0

    if args.dry_run:
        with admin_transaction() as session:
            counts = _counts(session)
            print(json.dumps({"would_archive": counts}, indent=2))
            print("\nPreserved: tenants, users, tenant_memberships, roles, role_permissions,")
            print("user_roles, groups, group_memberships, documents, document_access_policies,")
            print("document_chunks, evaluation_datasets, evaluation_cases")
        return 0

    with admin_transaction() as session:
        result = archive_demo_data(
            session,
            actor_user_id=uuid.uuid4(),
            actor_email="cli:reset_demo_data",
            include_application_audit=args.include_application_audit,
        )
    print(json.dumps(result, indent=2))
    print(f"\nRestore with: python -m scripts.reset_demo_data --restore {result['batch_id']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
