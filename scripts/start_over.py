"""
Start over with an empty database, keeping the user accounts
============================================================
Run from the project folder:

    python scripts/start_over.py

Keeps:   every user account (username, password, role, office, security
         question), so everyone signs in as before.
Deletes: everything else - all tables in the public schema, every
         backup_* schema, predictions, office uploads, interventions,
         the activity log and registered models.
Then:    creates the new tables (database/schema.py) and puts the
         accounts back.

Works whether the database has the old design, the new design, or both
(old tables moved to a backup schema). Everything happens in a single
transaction: if any step fails, nothing is changed.

After this, the MIS Office registers the model bundle again (Model
Bundles), and each office uploads its data for the current term.
"""
from __future__ import annotations

import getpass
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import psycopg2  # noqa: E402

import config  # noqa: E402
from database.schema import ROLE_ROWS, SCHEMA_SQL, RISK_LEVEL_ROWS  # noqa: E402

ROLE_IDS = {name: rid for rid, name, _ in ROLE_ROWS}
ACCOUNT_COLS = ["username", "password_hash", "full_name", "email", "office",
                "is_active", "created_at", "last_login", "security_question",
                "security_answer_hash", "force_password_change"]


def _columns(cur, table: str) -> set[str]:
    cur.execute("SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = %s", (table,))
    return {r[0] for r in cur.fetchall()}


def read_accounts(cur) -> list[dict]:
    """Accounts from public.users, old design (text role) or new (role_id)."""
    cols = _columns(cur, "users")
    if not cols:
        return []
    have = [c for c in ACCOUNT_COLS if c in cols]
    if "role_id" in cols:
        cur.execute(f"SELECT {', '.join('u.' + c for c in have)}, r.role_name "
                    "FROM public.users u LEFT JOIN public.roles r USING (role_id) "
                    "ORDER BY u.user_id")
    elif "role" in cols:
        cur.execute(f"SELECT {', '.join(have)}, role FROM public.users ORDER BY user_id")
    else:
        return []
    out = []
    for row in cur.fetchall():
        rec = dict(zip(have + ["role"], row))
        rec["role"] = str(rec.get("role") or "").strip().lower()
        out.append(rec)
    return out


def main() -> int:
    print(f"Database: {config.DB_NAME} on {config.DB_HOST}:{config.DB_PORT}\n")
    conn = psycopg2.connect(host=config.DB_HOST, port=config.DB_PORT,
                            dbname=config.DB_NAME, user=config.DB_USER,
                            password=config.DB_PASSWORD)
    cur = conn.cursor()

    accounts = read_accounts(cur)
    keep = [a for a in accounts if a["role"] in ROLE_IDS]
    skipped = [a for a in accounts if a["role"] not in ROLE_IDS]

    cur.execute("SELECT nspname FROM pg_namespace WHERE nspname LIKE 'backup%' ORDER BY 1")
    backups = [r[0] for r in cur.fetchall()]
    cur.execute("SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' ORDER BY 1")
    tables = [r[0] for r in cur.fetchall()]
    conn.rollback()

    print(f"KEEP {len(keep)} account(s):")
    for a in keep:
        print(f"   {a['username']:<20} {a['role']}")
    for a in skipped:
        print(f"   (cannot keep '{a['username']}': unknown role '{a['role']}')")
    print(f"\nDELETE {len(tables)} table(s) in public: " + (", ".join(tables) or "none"))
    print("DELETE backup schema(s): " + (", ".join(backups) or "none"))
    print("\nThis cannot be undone.")
    if input("Type START OVER to continue: ").strip() != "START OVER":
        print("Cancelled. Nothing was changed.")
        return 1

    try:
        for schema in backups:
            cur.execute(f'DROP SCHEMA "{schema}" CASCADE')
        cur.execute("SELECT table_name FROM information_schema.views "
                    "WHERE table_schema = 'public'")
        for (v,) in cur.fetchall():
            cur.execute(f'DROP VIEW IF EXISTS public."{v}" CASCADE')
        for t in tables:
            cur.execute(f'DROP TABLE IF EXISTS public."{t}" CASCADE')
        cur.execute("SELECT sequence_name FROM information_schema.sequences "
                    "WHERE sequence_schema = 'public'")
        for (s,) in cur.fetchall():
            cur.execute(f'DROP SEQUENCE IF EXISTS public."{s}" CASCADE')

        cur.execute(SCHEMA_SQL)
        for rid, name, desc in ROLE_ROWS:
            cur.execute("INSERT INTO public.roles VALUES (%s, %s, %s)", (rid, name, desc))
        for row in RISK_LEVEL_ROWS:
            cur.execute("INSERT INTO public.dim_risk_level (risk_level_id, risk_label, "
                        "min_score, max_score, description, color_hex) "
                        "VALUES (%s, %s, %s, %s, %s, %s)", row)
        for a in keep:
            rec = {k: a[k] for k in ACCOUNT_COLS if k in a}
            rec["role_id"] = ROLE_IDS[a["role"]]
            cols = list(rec)
            cur.execute(f"INSERT INTO public.users ({', '.join(cols)}) "
                        f"VALUES ({', '.join(['%s'] * len(cols))})",
                        [rec[c] for c in cols])

        cur.execute("SELECT COUNT(*) FROM public.users WHERE role_id = %s AND is_active",
                    (ROLE_IDS["mis"],))
        if cur.fetchone()[0] == 0:
            import bcrypt
            print("\nNo active MIS Office account was kept. Create one now "
                  "(it manages every other account).")
            username = input("  Username: ").strip()
            full_name = input("  Full name: ").strip() or username
            while True:
                pw = getpass.getpass("  Password (8+ characters): ")
                if len(pw) >= 8 and pw == getpass.getpass("  Repeat password: "):
                    break
                print("  Passwords must match and be at least 8 characters.")
            cur.execute("INSERT INTO public.users (role_id, username, password_hash, "
                        "full_name, office) VALUES (%s, %s, %s, %s, %s)",
                        (ROLE_IDS["mis"], username,
                         bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode(),
                         full_name, "Management Information System"))
        conn.commit()
    except Exception as exc:
        conn.rollback()
        print(f"\nSomething went wrong, so NOTHING was changed:\n  {exc}")
        return 1

    cur.execute("SELECT COUNT(*) FROM public.users")
    n = cur.fetchone()[0]
    conn.close()
    print(f"\nDone. The database is empty except for {n} user account(s).")
    print("Next: start the app, the MIS Office registers the model bundle again,")
    print("and each office uploads its data.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
