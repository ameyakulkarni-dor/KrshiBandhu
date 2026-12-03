"""One-command deployer to Hugging Face Spaces (Free Docker tier).

Automatically creates the Docker Space if needed and uploads all project files
(handling >10 MB WAV files via Hugging Face LFS automatically without rewriting Git history).

Usage:
    .venv\\Scripts\\python.exe deploy_hf.py <hf-username>/KrshiBandhu
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

IGNORE_PATTERNS = [
    ".git/*",
    ".git/**",
    ".venv/*",
    ".venv/**",
    "venv/*",
    "__pycache__/*",
    "**/__pycache__/*",
    "*.pyc",
    ".pytest_cache/*",
    ".pytest_cache/**",
    "data/snapshots/*",
    "data/snapshots/**",
    "data/*.db",
    "data/test_*.jpg",
    "data/models/*.pt",
]


def main() -> int:
    ap = argparse.ArgumentParser(description="Deploy KrshiBandhu to Hugging Face Spaces (Free Docker)")
    ap.add_argument("repo_id", help="Target Space ID, e.g. your-hf-username/KrshiBandhu")
    ap.add_argument("--token", default=None, help="Hugging Face Write token (or set HF_TOKEN / login interactively)")
    ap.add_argument("--private", action="store_true", help="Create Space as private instead of public")
    args = ap.parse_args()

    if "/" not in args.repo_id:
        print("Error: repo_id must be '<hf-username>/KrshiBandhu'")
        return 1

    try:
        from huggingface_hub import HfApi, login
    except ImportError:
        print("Installing huggingface_hub into your virtual environment...")
        import subprocess
        subprocess.check_call([sys.executable, "-m", "pip", "install", "huggingface_hub"])
        from huggingface_hub import HfApi, login

    token = args.token
    api = HfApi(token=token)
    try:
        who = api.whoami()
        print(f"Authenticated as: {who.get('name')}")
    except Exception:
        print("\nPaste a Hugging Face Access Token with WRITE permission")
        print("(Create one free at: https://huggingface.co/settings/tokens )\n")
        login()
        api = HfApi()

    print(f"Ensuring Docker Space '{args.repo_id}' exists...")
    api.create_repo(
        repo_id=args.repo_id,
        repo_type="space",
        space_sdk="docker",
        private=args.private,
        exist_ok=True,
    )

    print("Uploading KrshiBandhu files (large audio files automatically use LFS)...")
    api.upload_folder(
        folder_path=str(ROOT),
        repo_id=args.repo_id,
        repo_type="space",
        ignore_patterns=IGNORE_PATTERNS,
        commit_message="Deploy KrshiBandhu AI Farm Guardian",
    )

    owner, name = args.repo_id.split("/", 1)
    subdomain = f"{owner}-{name}".lower().replace("_", "-")
    print("\n=======================================================")
    print("  Deployment uploaded to Hugging Face Spaces!")
    print(f"  Build Logs: https://huggingface.co/spaces/{args.repo_id}")
    print(f"  Public App: https://{subdomain}.hf.space")
    print("=======================================================\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
