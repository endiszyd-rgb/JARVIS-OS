"""CL-106: the owner's confirmation as a signed, single-purpose proof.

The JARVIS backend signs exactly what the owner confirmed; AutoLogika holds only the public key. Nothing here is a model
tool, and callers must never put a proof into a tool result, a prompt or a log. It protects against the model and against
a stolen device key. It does not protect against a taken-over JARVIS server, and a spoken "tak" proves the words, not the
person: AutoLogika decides which ``channel`` it accepts.

Format agreed in GPT-103 (contract-v1.md, AutoLogika PR #114): base64url(claims) "." base64url(signature), no padding;
Ed25519 over the exact claims bytes. ``aud`` keeps a signature from being usable for anything else.
"""
import base64
import json
import re
import time
import uuid

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

AUDIENCE = 'autologika-bridge-v1'
MAX_AGE_SECONDS = 60
CLOCK_SKEW_SECONDS = 30
CHANNELS = ('panel', 'voice')
REF = re.compile(r'[A-Za-z0-9_-]{1,128}')
UUID = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')
BOUND = ('operation_id', 'plan_sha256', 'workshop_id', 'provider_id', 'generation', 'principal_id')
CLAIMS = {*BOUND, 'v', 'aud', 'kid', 'owner_id', 'session_id', 'turn_id', 'proof_id', 'channel', 'iat', 'exp'}


class ProofError(ValueError):
    pass


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')


def _unb64(text):
    if not re.fullmatch(r'[A-Za-z0-9_-]+', text):
        raise ProofError('format')
    try:
        data = base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))
    except ValueError:
        raise ProofError('format') from None
    if _b64(data) != text:  # one encoding per value, otherwise the same proof has several spellings
        raise ProofError('format')
    return data


def _check(claims):
    if not isinstance(claims, dict) or set(claims) != CLAIMS or type(claims['v']) is not int or claims['v'] != 1:
        raise ProofError('claims')
    if not all(isinstance(claims[k], str) for k in CLAIMS - {'v', 'iat', 'exp'}):
        raise ProofError('claims')
    if not all(type(claims[k]) is int and claims[k] >= 0 for k in ('iat', 'exp')):
        raise ProofError('claims')
    if (claims['aud'] != AUDIENCE or not UUID.fullmatch(claims['operation_id']) or not UUID.fullmatch(claims['proof_id']) or not re.fullmatch(r'[0-9a-f]{64}', claims['plan_sha256'])
            or not all(REF.fullmatch(claims[k]) for k in ('kid', 'workshop_id', 'provider_id', 'generation', 'principal_id', 'owner_id', 'session_id', 'turn_id'))
            or claims['channel'] not in CHANNELS):
        raise ProofError('claims')
    if not 0 < claims['exp'] - claims['iat'] <= MAX_AGE_SECONDS:
        raise ProofError('claims')
    return claims


def issue(key: Ed25519PrivateKey, *, now=None, ttl=MAX_AGE_SECONDS, proof_id=None, preview_expires=None, **values):
    """``values``: every claim except v, aud, iat, exp and proof_id. Call it only for a real approval event of the owner.
    ``preview_expires``: end of the preview; pass it always when the proof is going to be sent."""
    iat = int(time.time() if now is None else now)
    if preview_expires is not None:  # epoch seconds on this computer's clock; AutoLogika refuses a proof that outlives its preview
        ttl = min(ttl, int(preview_expires) - iat)
        if ttl <= 0:
            raise ProofError('expired')
    claims = _check({**values, 'v': 1, 'aud': AUDIENCE, 'iat': iat, 'exp': iat + ttl, 'proof_id': proof_id or str(uuid.uuid4())})
    body = json.dumps(claims, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return _b64(body) + '.' + _b64(key.sign(body))


def verify(keys: dict[str, Ed25519PublicKey], proof, expected, *, now=None, channels=('panel',)):
    """Reference verifier for GPT-104. ``expected`` holds every BOUND value, taken from authentication and the stored
    preview, never from the request text. ``keys``: public keys pinned at pairing, by kid. The caller must still store
    ``proof_id`` as unique in the commit transaction. ``channels``: the server's policy; voice proves that someone said
    yes, not who, so it works only when the policy names it."""
    if set(expected) != set(BOUND):
        raise TypeError('expected must hold exactly: ' + ', '.join(BOUND))
    if not isinstance(proof, str) or len(proof) > 2048 or proof.count('.') != 1:
        raise ProofError('format')
    body, signature = map(_unb64, proof.split('.'))

    def unique(pairs):
        if len({k for k, _ in pairs}) != len(pairs):
            raise ProofError('claims')
        return dict(pairs)
    try:
        claims = json.loads(body.decode('utf-8'), object_pairs_hook=unique)
    except ProofError:
        raise
    except (ValueError, RecursionError):
        raise ProofError('claims') from None
    key = keys.get(claims['kid']) if isinstance(claims, dict) and isinstance(claims.get('kid'), str) else None
    if key is None:
        raise ProofError('key')
    try:
        key.verify(signature, body)
    except InvalidSignature:
        raise ProofError('signature') from None
    _check(claims)
    if any(claims[k] != expected[k] for k in BOUND):
        raise ProofError('binding')
    if claims['channel'] not in channels:
        raise ProofError('channel')
    now = time.time() if now is None else now
    if claims['iat'] > now + CLOCK_SKEW_SECONDS or now >= claims['exp']:
        raise ProofError('expired')
    return claims


def public_text(key: Ed25519PrivateKey):
    return _b64(key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))
