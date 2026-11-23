"""Revisa acceso a los orígenes que lee el ETL, sin cargar datos en PostgreSQL.

Ejecutar desde Analitycs/service con python check_firebase_connection.py.
"""

from app.etl.etl_firestore_to_postgres import (
    extract_activity,
    extract_app_usage,
    extract_challenges,
    extract_tasks,
    extract_user_groups,
    extract_users,
    init_firestore,
)


SOURCES = (
    ("users/{uid}", extract_users),
    ("users/{uid}/activity/{fecha}", extract_activity),
    ("users/{uid}/appUsage/{id}", extract_app_usage),
    ("users/{uid}/tasks/{id}", extract_tasks),
    ("groups/{id}/challenges/{id}", extract_challenges),
    ("groups/{id}: participants y joined (o members histórico)", extract_user_groups),
)


def main() -> int:
    try:
        db = init_firestore()
    except Exception as exc:
        print(f"ERROR al iniciar el cliente de Firestore: {exc}")
        return 1

    any_error = False
    for path, extract in SOURCES:
        try:
            sample = next(iter(extract(db)), None)
        except Exception as exc:
            print(f"ERROR al leer {path}: {exc}")
            any_error = True
            continue

        if sample is None:
            print(f"AVISO {path}: sin registros de origen")
        else:
            _, data = sample
            print(f"OK {path}: accesible, campos={sorted(data)}")

    if any_error:
        print("Terminó con errores de lectura en al menos un origen.")
        return 1

    print("Diagnóstico de lectura completo. Para cargar los datos, ejecutá:")
    print("    python -m app.etl.etl_firestore_to_postgres")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
