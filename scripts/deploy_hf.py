"""Deploy InvoicePilot to a Hugging Face Space (Docker SDK). Superseded: Docker Spaces now need HF PRO; the hosted demo runs on
Render instead (render.yaml + Dockerfile.render). Kept for anyone with PRO.

Uploads only what the app needs (code, UI source, master data, demo files + recorded fixtures, results, docs) with
huggingface_hub, which stores binary files the way the Hub requires. Uses the token saved by `hf auth login`; it never reads
or prints the token itself.

  .venv/bin/hf auth login                       # paste the HF token in YOUR terminal
  .venv/bin/python scripts/deploy_hf.py --space <hf-username>/invoicepilot
  .venv/bin/python scripts/deploy_hf.py --space <hf-username>/invoicepilot --secrets-from-env   # optional, see below
  .venv/bin/python scripts/deploy_hf.py --space <hf-username>/invoicepilot --public             # at submission

--secrets-from-env copies the email/LLM keys from .env into the Space's encrypted secrets via the Hub API (nothing is
printed). Without it, add them in the Space settings page by hand.
"""
from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

INCLUDE = ["app", "frontend/src", "frontend/index.html", "frontend/package.json", "frontend/package-lock.json", "frontend/vite.config.js",
           "data/master", "data/demo", "docs", "results", "requirements.txt", "Dockerfile", ".dockerignore", "README.md"]
EXCLUDE_PARTS = {"__pycache__", "cases", "node_modules", "dist"}
SECRETS = ["GROQ_API_KEY", "GEMINI_API_KEY", "GMAIL_ADDRESS", "BREVO_API_KEY", "RESEND_API_KEY"]

FRONT = """---
title: InvoicePilot
emoji: 🧾
colorFrom: indigo
colorTo: green
sdk: docker
app_port: 7860
pinned: false
short_description: Invoice PDF to a checked, explainable payment decision
---

"""


def stage(dst: Path):
    for rel in INCLUDE:
        src = ROOT / rel
        if not src.exists():
            continue
        if src.is_dir():
            shutil.copytree(src, dst / rel, ignore=lambda d, names: [n for n in names if n in EXCLUDE_PARTS or n.endswith((".log", ".pid"))])
        else:
            (dst / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst / rel)
    readme = dst / "README.md"
    readme.write_text(FRONT + (readme.read_text() if readme.exists() else "# InvoicePilot\n"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--space", required=True, help="<hf-username>/<space-name>")
    ap.add_argument("--secrets-from-env", action="store_true")
    ap.add_argument("--public", action="store_true", help="make the Space public (default: private until submission)")
    ap.add_argument("--public-url", help="defaults to https://<user>-<space>.hf.space")
    a = ap.parse_args()
    from huggingface_hub import HfApi
    api = HfApi()
    who = api.whoami()["name"]                      # fails clearly if `hf auth login` was not run
    print(f"logged in to Hugging Face as {who}")
    api.create_repo(a.space, repo_type="space", space_sdk="docker", exist_ok=True, private=not a.public)
    if a.public:
        api.update_repo_settings(a.space, repo_type="space", private=False)
    user, name = a.space.split("/")
    url = a.public_url or f"https://{user.lower()}-{name.lower().replace('_', '-')}.hf.space"
    api.add_space_variable(a.space, "PUBLIC_BASE_URL", url)
    api.add_space_variable(a.space, "PUBLIC_MODE", "1")      # upload limits on the Space (app/limits.py); off locally
    if a.secrets_from_env:
        from dotenv import dotenv_values
        env = dotenv_values(ROOT / ".env")
        for k in SECRETS:
            if env.get(k):
                api.add_space_secret(a.space, k, env[k])
                print(f"secret {k}: set")
            else:
                print(f"secret {k}: not in .env, skipped")
    with tempfile.TemporaryDirectory() as tmp:
        stage(Path(tmp))
        api.upload_folder(repo_id=a.space, repo_type="space", folder_path=tmp, commit_message="Deploy InvoicePilot",
                          delete_patterns=["app/**", "data/**", "frontend/**", "docs/**", "results/**"])
    print(f"uploaded. Build logs: https://huggingface.co/spaces/{a.space}  ->  app: {url}")


if __name__ == "__main__":
    sys.exit(main())
