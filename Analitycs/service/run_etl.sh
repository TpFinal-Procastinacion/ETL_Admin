#!/usr/bin/env bash
cd "/home/Alumno26.DIOSQUEZ.Mirko@ipm.edu.ar/Escritorio/MIRKO/AdminAnalitycs/Analitycs/service" || exit 1
exec .venv/bin/python -m app.etl.etl_firestore_to_postgres >> logs/etl.log 2>&1
