"""Create .env with fresh random secrets. Never overwrites an existing file."""

from __future__ import annotations

import base64
import os
import secrets
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / ".env"


def main() -> None:
    if PATH.exists():
        print(".env already exists, left untouched")
        return
    public, secret = f"pk-lf-{secrets.token_hex(16)}", f"sk-lf-{secrets.token_hex(16)}"
    values = {
        "VAULT_KEY": base64.urlsafe_b64encode(os.urandom(32)).decode(),
        "VAULT_INGEST_TOKEN": secrets.token_hex(24),
        "VAULT_READER_TOKEN": secrets.token_hex(24),
        "GRAFANA_PASSWORD": secrets.token_hex(12),
        "LANGFUSE_PUBLIC_KEY": public,
        "LANGFUSE_SECRET_KEY": secret,
        "LANGFUSE_BASIC_AUTH": base64.b64encode(f"{public}:{secret}".encode()).decode(),
        "LANGFUSE_USER_PASSWORD": secrets.token_hex(12),
        "LANGFUSE_DB_PASSWORD": secrets.token_hex(16),
        "LANGFUSE_SALT": secrets.token_hex(16),
        "LANGFUSE_ENCRYPTION_KEY": secrets.token_hex(32),
    }
    PATH.touch(mode=0o600)
    PATH.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
    print("wrote .env")


if __name__ == "__main__":
    main()
