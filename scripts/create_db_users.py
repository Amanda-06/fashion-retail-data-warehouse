"""Membuat akun login untuk role etl_writer dan bi_reader. Password dibaca dari .env (tidak ada di repo).

Jalankan sekali (setelah docker compose up):  python scripts/create_db_users.py
Aman dijalankan ulang: akun yang sudah ada hanya diperbarui password-nya.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import psycopg2                      # noqa: E402
from psycopg2 import sql             # noqa: E402

from src import config               # noqa: E402

ACCOUNTS = [("ETL_DB_USER", "ETL_DB_PASSWORD", "etl_writer"),
            ("BI_DB_USER", "BI_DB_PASSWORD", "bi_reader")]


def main():
    conn = psycopg2.connect(**config.DB)
    conn.autocommit = True
    with conn.cursor() as cur:
        for user_var, pw_var, role in ACCOUNTS:
            user, pw = os.getenv(user_var), os.getenv(pw_var)
            if not user or not pw or pw.startswith("ganti_"):
                sys.exit(f"Isi {user_var} dan {pw_var} di .env (password jangan 'ganti_...').")
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (user,))
            exists = cur.fetchone()
            verb = "ALTER" if exists else "CREATE"
            cur.execute(sql.SQL(verb + " ROLE {} LOGIN PASSWORD %s").format(sql.Identifier(user)), (pw,))
            cur.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(role), sql.Identifier(user)))
            print(f"OK: akun '{user}' ({'diperbarui' if exists else 'dibuat'}) -> role {role}")
    conn.close()


if __name__ == "__main__":
    main()
