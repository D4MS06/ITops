"""Per-device trust for Proxmox HTTPS, independent of system and SSH trust."""

import asyncio
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import ssl

from cryptography import x509
from pydantic import Field

from monitoring.services.collector_models import Contract


class TrustedCertificate(Contract):
    module: str
    record_id: str
    ip: str
    pem: str = Field(max_length=32768)
    approved_by: str
    approved_at: float


def fingerprint(pem):
    der = ssl.PEM_cert_to_DER_cert(pem)
    return hashlib.sha256(der).digest().hex(":").upper()


def describe(pem):
    cert = x509.load_pem_x509_certificate(pem.encode("ascii"))
    now = datetime.now(timezone.utc)
    if not cert.not_valid_before_utc <= now <= cert.not_valid_after_utc:
        raise ValueError("Certificat hors période de validité")
    try:
        if cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
            raise ValueError("Un certificat d’autorité ne peut pas être approuvé")
    except x509.ExtensionNotFound:
        pass
    names = cert.subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)
    return dict(
        fingerprint=fingerprint(pem),
        name=names[0].value[:128] if names else "",
        expires=cert.not_valid_after_utc.date().isoformat(),
    )


async def inspect_certificate(ip, timeout):
    # Discovery only. No HTTP request or application credentials on this socket.
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    async with asyncio.timeout(timeout):
        _, writer = await asyncio.open_connection(ip, 8006, ssl=ctx)
        try:
            der = writer.get_extra_info("ssl_object").getpeercert(binary_form=True)
            if not der or len(der) > 24000:
                raise ValueError
            return ssl.DER_cert_to_PEM_cert(der)
        finally:
            writer.close()


@lru_cache(maxsize=32)
def pinned_context(pem):
    # Only the approved leaf is trusted. OpenSSL checks the signature chain,
    # purpose and dates. The exact leaf replaces the usual DNS/IP identity.
    expected = ssl.PEM_cert_to_DER_cert(pem)

    class PinnedTLS(ssl.SSLObject):
        def do_handshake(self):
            super().do_handshake()
            if self.getpeercert(binary_form=True) != expected:
                raise ssl.SSLCertVerificationError("Certificat différent")

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    ctx.load_verify_locations(cadata=pem)
    ctx.sslobject_class = PinnedTLS
    return ctx
