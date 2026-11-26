"""Local secrets generator, standard library only. Run from repository root."""

import base64
import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def create_env(path):
    values = (ROOT / ".env.example").read_text(encoding="utf-8")
    for key in [
        "SECRET_KEY",
        "POSTGRES_PASSWORD",
        "REDIS_PASSWORD",
        "MINIO_ROOT_PASSWORD",
        "S3_SECRET_KEY",
        "DEMO_PASSWORD",
    ]:
        values = values.replace(f"{key}=GENERATE", f"{key}={secrets.token_urlsafe(36)}")
    mfa_key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
    values = values.replace("MFA_ENCRYPTION_KEY=GENERATE", f"MFA_ENCRYPTION_KEY={mfa_key}")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as output:
        output.write(values)


if __name__ == "__main__":
    try:
        create_env(ROOT / ".env")
    except FileExistsError:
        raise SystemExit(".env already exists; not overwritten.")
    print("Created .env with unique local secrets. Open it locally to see DEMO_PASSWORD.")
