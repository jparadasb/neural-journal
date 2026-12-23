import os
import secrets

from cryptography.fernet import Fernet

with os.fdopen(os.open(".env", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
    for name in ["POSTGRES_PASSWORD", "ADMIN_TOKEN", "GATEWAY_TOKEN", "HEALTH_TOKEN"]:
        print(name + "=" + secrets.token_hex(32), file=f)
    print("DATA_KEY=" + Fernet.generate_key().decode(), file=f)
