"""
Crea el SUPERADMIN directamente en PostgreSQL (no pasa por Firebase ni por el ETL).

Uso (desde Analitycs/service):
    python -m app.cli.create_superadmin
    python -m app.cli.create_superadmin --username root --email root@empresa.com

La contraseña se pide por terminal (no queda en el historial) y se guarda
hasheada con bcrypt. Solo puede existir UN superadmin.
"""
import argparse
import getpass
import os
import sys

import bcrypt

from app.db.postgres import get_pool

MIN_PASSWORD_LEN = 8


def main() -> int:
    parser = argparse.ArgumentParser(description="Crear el SUPERADMIN")
    parser.add_argument("--username", required=False)
    parser.add_argument("--email", required=False)
    args = parser.parse_args()

    username = args.username or input("Username: ").strip()
    email = args.email or input("Email (opcional): ").strip() or None
    if not username:
        print("❌ El username es obligatorio.")
        return 1

    password = os.environ.get("SUPERADMIN_PASSWORD")  # opcional (automatización/tests)
    if password is None:
        password = getpass.getpass("Contraseña: ")
        if len(password) >= MIN_PASSWORD_LEN and password != getpass.getpass("Repetir contraseña: "):
            print("❌ Las contraseñas no coinciden.")
            return 1
    if len(password) < MIN_PASSWORD_LEN:
        print(f"❌ La contraseña debe tener al menos {MIN_PASSWORD_LEN} caracteres.")
        return 1

    password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()

    with get_pool().connection() as conn:
        exists = conn.execute(
            "SELECT username FROM admin_users WHERE rol = 'SUPERADMIN'"
        ).fetchone()
        if exists:
            print(f"❌ Ya existe un SUPERADMIN ('{exists[0]}'). Solo puede haber uno.")
            return 1
        conn.execute(
            "INSERT INTO admin_users (username, email, password_hash, rol) "
            "VALUES (%s, %s, %s, 'SUPERADMIN')",
            (username, email, password_hash),
        )

    print(f"✅ SUPERADMIN '{username}' creado.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
