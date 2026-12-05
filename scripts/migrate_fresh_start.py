"""
Move the database to the new design (fresh start)
=================================================
Run once, from the project folder:

    python scripts/migrate_fresh_start.py

What it does:
  1. Moves EVERY table in the public schema into a new backup schema
     (backup_YYYYMMDD_HHMM). Nothing is deleted: the old data stays there
     and can be read or copied back with pgAdmin.
  2. Creates the new tables (database/schema.py).
  3. Optionally copies the existing user accounts and registered model
     bundles into the new tables, so people can still sign in and the MIS
     Office does not have to register the model again.
  4. If there is no active MIS Office account afterwards, asks you to
     create one (the MIS Office manages every other account).

Predictions, interventions, office uploads and the activity log start
empty, as chosen for the fresh start.
"""
from __future__ import annotations

import getpass
import os
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import psycopg2  # noqa: E402

import config  # noqa: E402
from database.schema import ROLE_ROWS, ensure_schema  # noqa: E402

ROLE_IDS = {name: rid for rid, name, _ in ROLE_ROWS}


def _ask_yes(prompt: str, default: bool = True) -> bool:
    hint = "[Y/n]" if default else "[y/N]"
    ans = input(f"{prompt} {hint} ").strip().lower()
    return default if not ans else ans.startswith("y")


def _public_tables(cur) -> list[str]:
    cur.execute("SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' "
                "ORDER BY table_name")
    return [r[0] for r in cur.fetchall()]


def _public_views(cur) -> list[str]:
    cur.execute("SELECT table_name FROM information_schema.views "
                "WHERE table_schema = 'public' ORDER BY table_name")
    return [r[0] for r in cur.fetchall()]


def _columns(cur, schema: str, table: str) -> set[str]:
    cur.execute("SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = %s AND table_name = %s", (schema, table))
    return {r[0] for r in cur.fetchall()}


def copy_users(cur, backup: str) -> int:
    cols = _columns(cur, backup, "users")
    if not cols:
        return 0
    want = ["username", "password_hash", "full_name", "email", "role", "office",
            "is_active", "created_at", "last_login", "security_question",
            "security_answer_hash", "force_password_change"]
    have = [c for c in want if c in cols]
    cur.execute(f'SELECT {", ".join(have)} FROM "{backup}".users ORDER BY user_id')
    n = 0
    for row in cur.fetchall():
        rec = dict(zip(have, row))
        role = str(rec.pop("role", "") or "").strip().lower()
        role_id = ROLE_IDS.get(role)
        if role_id is None:
            print(f"  skipped '{rec.get('username')}': unknown role '{role}'")
            continue
        rec["role_id"] = role_id
        keys = list(rec)
        cur.execute(
            f"INSERT INTO public.users ({', '.join(keys)}) "
            f"VALUES ({', '.join(['%s'] * len(keys))})",
            [rec[k] for k in keys])
        n += 1
    return n


def copy_models(cur, backup: str) -> int:
    cols = _columns(cur, backup, "model_registry")
    if not cols:
        return 0
    have = [c for c in ("model_name", "model_type", "created_at", "is_active",
                        "metadata", "model_blob") if c in cols]
    cur.execute(f'SELECT {", ".join(have)} FROM "{backup}".model_registry '
                "ORDER BY created_at, model_id")
    rows = cur.fetchall()
    for i, row in enumerate(rows, start=1):
        rec = dict(zip(have, row))
        rec["version"] = f"v{i}"
        keys = list(rec)
        cur.execute(
            f"INSERT INTO public.model_registry ({', '.join(keys)}) "
            f"VALUES ({', '.join(['%s'] * len(keys))})",
            [psycopg2.extras.Json(rec[k]) if k == "metadata" and isinstance(rec[k], dict)
             else rec[k] for k in keys])
    return len(rows)


def create_mis_account(cur) -> None:
    import bcrypt
    print("\nCreate the first MIS Office account (it manages every other account).")
    username = input("  Username: ").strip()
    full_name = input("  Full name: ").strip() or username
    while True:
        pw = getpass.getpass("  Password (8+ characters): ")
        if len(pw) >= 8 and pw == getpass.getpass("  Repeat password: "):
            break
        print("  Passwords must match and be at least 8 characters.")
    cur.execute(
        "INSERT INTO public.users (role_id, username, password_hash, full_name, office) "
        "VALUES (%s, %s, %s, %s, %s)",
        (ROLE_IDS["mis"], username,
         bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode(),
         full_name, "Management Information System"))


def main() -> int:
    import psycopg2.extras  # noqa: F401  (Json used in copy_models)
    print(f"Database: {config.DB_NAME} on {config.DB_HOST}:{config.DB_PORT}")
    conn = psycopg2.connect(host=config.DB_HOST, port=config.DB_PORT,
                            dbname=config.DB_NAME, user=config.DB_USER,
                            password=config.DB_PASSWORD)
    cur = conn.cursor()
    tables = _public_tables(cur)
    views = _public_views(cur)
    if not tables and not views:
        print("The public schema is empty; creating the new tables.")
        ensure_schema(conn)
        backup = None
    else:
        backup = "backup_" + datetime.now().strftime("%Y%m%d_%H%M")
        print(f"\nThese {len(tables)} tables will be MOVED (not deleted) to "
              f"schema '{backup}':\n  " + ", ".join(tables))
        if views:
            print("These views depend on them and will be moved too:\n  "
                  + ", ".join(views))
        print("\nThe app will start with empty predictions, interventions, "
              "uploads and activity log.")
        if input("Type MOVE to continue: ").strip() != "MOVE":
            print("Cancelled. Nothing was changed.")
            return 1
        try:
            cur.execute(f'CREATE SCHEMA "{backup}"')
            for v in views:
                cur.execute(f'ALTER VIEW public."{v}" SET SCHEMA "{backup}"')
            for t in tables:
                cur.execute(f'ALTER TABLE public."{t}" SET SCHEMA "{backup}"')
            conn.commit()
        except Exception as exc:
            conn.rollback()
            print(f"Could not move the old tables, nothing was changed: {exc}")
            return 1
        print(f"Moved to {backup}.")
        ensure_schema(conn)
        print("New tables created.")

        if backup and _ask_yes("Copy the existing user accounts?"):
            print(f"  {copy_users(cur, backup)} account(s) copied.")
        if backup and _ask_yes("Copy the registered model bundles?"):
            print(f"  {copy_models(cur, backup)} model(s) copied.")
        conn.commit()

    cur.execute("SELECT COUNT(*) FROM public.users "
                "WHERE role_id = %s AND is_active", (ROLE_IDS["mis"],))
    if cur.fetchone()[0] == 0:
        create_mis_account(cur)
        conn.commit()

    print("\nDone. The app can be started now.")
    if backup:
        print(f"The old tables are kept in schema '{backup}'. Drop that schema "
              "only when you no longer need the old data.")
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
