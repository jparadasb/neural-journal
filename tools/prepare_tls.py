"""Provision a local development CA and a dedicated ingestion identity."""

import os
import secrets
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address
from pathlib import Path
from sys import argv

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

os.umask(0o077)
ip = IPv4Address(argv[1])
if not ip.is_private or ip.is_unspecified:
    raise SystemExit("Expected a private IPv4 address")
folder = Path(".private/tls")
folder.mkdir(parents=True, exist_ok=True)
now = datetime.now(UTC)
pem = serialization.Encoding.PEM


def identity(name, ca=None):
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(ca[0].subject if ca else subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=365 if ca else 3650))
        .add_extension(
            x509.BasicConstraints(ca=ca is None, path_length=None), critical=True
        )
    )
    if ca:
        builder = builder.add_extension(
            x509.SubjectAlternativeName([x509.DNSName(name), x509.IPAddress(ip)]), False
        ).add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
    return builder.sign(ca[1] if ca else key, hashes.SHA256()), key


def save(prefix, pair):
    cert, key = pair
    (folder / f"{prefix}.pem").write_bytes(cert.public_bytes(pem))
    (folder / f"{prefix}.key").write_bytes(
        key.private_bytes(
            pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )


if not (folder / "ca.key").exists():
    save("ca", identity("Neural Journal private CA"))
root = (
    x509.load_pem_x509_certificate((folder / "ca.pem").read_bytes()),
    serialization.load_pem_private_key((folder / "ca.key").read_bytes(), None),
)
save("server", identity("ingest.journal.home.arpa", root))
token = folder / "gateway.env"
if not token.exists():
    token.write_text(f"GATEWAY_TOKEN={secrets.token_hex(32)}\n")
(folder / "compose.env").write_text(f"INGEST_IP={ip}\nINGEST_UID={os.getuid()}\n")
