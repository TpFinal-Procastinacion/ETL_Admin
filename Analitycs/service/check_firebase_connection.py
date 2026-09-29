"""
Script de diagnóstico manual (NO es parte del ETL ni de los tests automáticos).

Verifica que:
  1. La credencial de service account en FIREBASE_CREDENTIALS_PATH es válida
     y permite autenticar contra el proyecto de Firebase.
  2. Cada una de las 6 colecciones que el ETL espera existe y tiene al menos
     un documento accesible (o avisa si está vacía / no existe).

Uso:
    cd service
    python check_firebase_connection.py
"""
import sys

import firebase_admin
from firebase_admin import credentials, firestore

from app.config import settings

COLLECTIONS = [
    "users",
    "user_activity",
    "app_usage",
    "challenges_progress",
    "tasks_sync",
    "group_memberships",
]


def main() -> int:
    print(f"Usando credencial: {settings.firebase_credentials_path}")
    try:
        cred = credentials.Certificate(settings.firebase_credentials_path)
        firebase_admin.initialize_app(cred)
    except Exception as exc:  # noqa: BLE001
        print(f"❌ No se pudo inicializar Firebase Admin SDK: {exc}")
        return 1

    try:
        db = firestore.client()
    except Exception as exc:  # noqa: BLE001
        print(f"❌ No se pudo crear el cliente de Firestore: {exc}")
        return 1

    print("✅ Conexión a Firebase establecida correctamente.\n")

    any_error = False
    for name in COLLECTIONS:
        try:
            docs = list(db.collection(name).limit(1).stream())
        except Exception as exc:  # noqa: BLE001
            print(f"❌ Error leyendo colección '{name}': {exc}")
            any_error = True
            continue

        if docs:
            sample_id = docs[0].id
            sample_keys = sorted(docs[0].to_dict().keys())
            print(f"✅ '{name}': accesible (ej. doc_id={sample_id!r}, campos={sample_keys})")
        else:
            print(f"⚠️  '{name}': accesible pero SIN documentos (colección vacía)")

    print()
    if any_error:
        print("Terminó con errores de lectura en al menos una colección.")
        return 1

    print("Diagnóstico completo. Si todas las colecciones muestran los campos")
    print("esperados por app/etl/transformers.py, ya podés correr el ETL real con:")
    print("    python -m app.etl.etl_firestore_to_postgres")
    return 0


if __name__ == "__main__":
    sys.exit(main())
