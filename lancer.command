#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x ".venv/bin/python" ]; then
  printf '\n[Studio] Création de l’environnement Python…\n'
  python3 -m venv .venv
fi
printf '\n[Studio] Vérification des dépendances…\n'
if ! .venv/bin/python -c "import fastapi,uvicorn,httpx,mistune,bleach,keyring,multipart,pypdf,ddgs" >/dev/null 2>&1; then
  .venv/bin/python -m pip install -r requirements.txt
fi
printf '\n[Studio] Ouverture de http://127.0.0.1:8765\n'
exec .venv/bin/python launch.py
