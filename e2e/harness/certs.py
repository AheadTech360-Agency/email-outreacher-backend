"""A throw-away certificate authority and a `localhost` server certificate for the harness's mail server (research R5).

The engine verifies every mail connection with Python's default SSL context (certificate and host name), and the
harness keeps it that way: instead of turning checks off, it gives GreenMail a certificate signed by this test CA and
starts every harness process with SSL_CERT_FILE pointing at a bundle that trusts it.

Python 3.13+ verifies strictly (VERIFY_X509_STRICT), so the CA and server certificate carry the extensions a strict
check wants: critical basic constraints and key usage, subject and authority key identifiers, and a SAN.
Nothing here leaves e2e/.state/certs/, which `down` deletes.
"""

import datetime as dt
import ipaddress
import shutil
from dataclasses import dataclass
from pathlib import Path

import certifi
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

VALID_DAYS = 30


@dataclass(frozen=True)
class CertPaths:
    folder: Path
    ca_cert: Path  # the test CA, PEM
    server_cert: Path  # localhost certificate, PEM
    server_key: Path  # its private key, PEM (unencrypted; local only)
    keystore: Path  # the same key and chain as PKCS#12, for GreenMail
    bundle: Path  # certifi's public CAs + the test CA: what SSL_CERT_FILE points at

    @property
    def complete(self) -> bool:
        return all(p.exists() for p in (self.ca_cert, self.server_cert, self.server_key, self.keystore, self.bundle))


def paths(state_dir: Path) -> CertPaths:
    folder = state_dir / "certs"
    return CertPaths(folder, folder / "ca.pem", folder / "server.pem", folder / "server-key.pem", folder / "greenmail.p12",
                     folder / "bundle.pem")  # fmt: skip


def _name(common_name: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Coldbrew E2E harness"),
                      x509.NameAttribute(NameOID.COMMON_NAME, common_name)])  # fmt: skip


def _make_ca(now: dt.datetime) -> tuple[ec.EllipticCurvePrivateKey, x509.Certificate]:
    key = ec.generate_private_key(ec.SECP256R1())
    name = _name("Coldbrew E2E test CA")
    ski = x509.SubjectKeyIdentifier.from_public_key(key.public_key())
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=VALID_DAYS))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True, content_commitment=False,
                                     key_encipherment=False, data_encipherment=False, key_agreement=False,
                                     encipher_only=False, decipher_only=False), critical=True)  # fmt: skip
        .add_extension(ski, critical=False)
        .sign(key, hashes.SHA256())
    )
    return key, cert


def _make_server(now: dt.datetime, ca_key: ec.EllipticCurvePrivateKey, ca_cert: x509.Certificate) -> tuple[ec.EllipticCurvePrivateKey, x509.Certificate]:
    key = ec.generate_private_key(ec.SECP256R1())
    ca_ski = ca_cert.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value
    cert = (
        x509.CertificateBuilder()
        .subject_name(_name("localhost"))
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=VALID_DAYS))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=True, key_encipherment=False, key_agreement=True, key_cert_sign=False,
                                     crl_sign=False, content_commitment=False, data_encipherment=False,
                                     encipher_only=False, decipher_only=False), critical=True)  # fmt: skip
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
                       critical=False)  # fmt: skip
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(ca_ski), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    return key, cert


def ensure_certs(state_dir: Path, keystore_password: str) -> CertPaths:
    """The harness's certificates, made once per `up` (kept until `down`)."""
    p = paths(state_dir)
    if p.complete:
        return p
    p.folder.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.UTC)
    ca_key, ca_cert = _make_ca(now)
    key, cert = _make_server(now, ca_key, ca_cert)

    pem = serialization.Encoding.PEM
    p.ca_cert.write_bytes(ca_cert.public_bytes(pem))
    p.server_cert.write_bytes(cert.public_bytes(pem) + ca_cert.public_bytes(pem))
    p.server_key.write_bytes(key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    # Java (GreenMail) reads PBES2/AES PKCS#12 since Java 11.
    encryption = (
        serialization.PrivateFormat.PKCS12.encryption_builder()
        .kdf_rounds(50000)
        .key_cert_algorithm(pkcs12.PBES.PBESv2SHA256AndAES256CBC)
        .hmac_hash(hashes.SHA256())
        .build(keystore_password.encode())
    )
    p.keystore.write_bytes(pkcs12.serialize_key_and_certificates(b"greenmail", key, cert, [ca_cert], encryption))
    p.bundle.write_bytes(Path(certifi.where()).read_bytes().rstrip(b"\n") + b"\n" + ca_cert.public_bytes(pem))
    return p


def remove_certs(state_dir: Path) -> None:
    shutil.rmtree(paths(state_dir).folder, ignore_errors=True)
