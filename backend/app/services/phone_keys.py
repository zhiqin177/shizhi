"""Short-lived P-256 pairing and authenticated messages compatible with browser Web Crypto."""

import base64
import hashlib
import hmac
import os

from cryptography.exceptions import InvalidTag
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pydantic import ValidationError

from app.core.errors import AppError
from app.schemas.briefs import Command, Envelope


def encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode(value: str) -> bytes:
    return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)


def denied():
    return AppError("reader_denied", "配对未生效、已撤销或已到期。请回电脑重新配对。", 401)


def derive(material, salt, info, length=32):
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(material)


class Vault:
    """An origin-specific wrapping key. No desktop credential is kept by the reader."""

    def __init__(self, invite, origin):
        self.scope = derive(invite.encode(), origin.encode(), b"shizhi/reader/v1/at-rest")

    def box(self, identifier):
        key = derive(self.scope, identifier.encode(), b"shizhi/reader/v1/device")
        return Fernet(base64.urlsafe_b64encode(key))

    def proof(self, identifier, value):
        return hmac.new(
            self.scope, b"confirm:" + identifier.encode() + b":" + value.encode(), hashlib.sha256
        ).hexdigest()

    def offer(self, identifier):
        key = ec.generate_private_key(ec.SECP256R1())
        raw = key.private_bytes(
            serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
        public = key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
        return self.box(identifier).encrypt(raw).decode(), encode(public)

    def open(self, identifier, sealed):
        if not sealed:
            raise denied()
        try:
            return self.box(identifier).decrypt(sealed.encode())
        except InvalidToken:
            raise denied() from None

    def exchange(self, grant, public):
        try:
            desktop = serialization.load_der_private_key(self.open(grant.id, grant.sealed), None)
            mobile = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), decode(public))
            shared = desktop.exchange(ec.ECDH(), mobile)
            raw = derive(shared, grant.id.encode(), b"shizhi/reader/v1/session", 64)
        except (TypeError, ValueError):
            raise denied() from None
        grant.sealed = self.box(grant.id).encrypt(raw).decode()
        return raw


def encrypted_response(identifier, keys, payload, request_iv="pair"):
    # A response is bound to a particular request, so cached ciphertext cannot replace a new reply.
    iv = os.urandom(12)
    context = f"reply:{identifier}:{request_iv}".encode()
    encrypted = AESGCM(keys[32:]).encrypt(iv, payload, context)
    return Envelope(id=identifier, iv=encode(iv), encrypted=encode(encrypted))


def command(keys, request):
    try:
        data = AESGCM(keys[:32]).decrypt(
            decode(request.iv), decode(request.encrypted), f"request:{request.id}".encode()
        )
        return Command.model_validate_json(data)
    except (InvalidTag, ValueError, ValidationError):
        raise denied() from None
