"""CL-106: signed owner confirmation. The same vectors are meant for the AutoLogika side (GPT-104)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from jarvis import live_voice, owner_proof

VECTORS = Path(__file__).resolve().parents[1] / 'docs' / 'contracts' / 'owner-proof-vectors.json'
DATA = json.loads(VECTORS.read_text(encoding='utf-8'))
KEY = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(DATA['seed_hex']))
KEYS = {'k1': KEY.public_key()}
EXPECTED = DATA['cases'][0]['expected']
VALUES = {**EXPECTED, 'owner_id': 'owner', 'session_id': 's1', 'turn_id': 't3', 'kid': 'k1', 'channel': 'panel'}


@pytest.mark.parametrize('case', DATA['cases'], ids=lambda case: case['name'])
def test_vectors(case):
    public = {DATA['kid']: Ed25519PublicKey.from_public_bytes(owner_proof._unb64(DATA['public_key']))}
    if case['result'] == 'ok':
        assert owner_proof.verify(public, case['proof'], case['expected'], now=case['now'], channels=tuple(case['channels']))['turn_id'] == 'turn_7'
    else:
        with pytest.raises(owner_proof.ProofError, match='^' + case['result'] + '$'):
            owner_proof.verify(public, case['proof'], case['expected'], now=case['now'], channels=tuple(case['channels']))


NODE = """
const c=require('crypto'),d=JSON.parse(require('fs').readFileSync(process.argv[1],'utf8'))
const key=c.createPublicKey({key:{kty:'OKP',crv:'Ed25519',x:d.public_key},format:'jwk'})
console.log(JSON.stringify(d.cases.map(({proof})=>{const [b,s,...rest]=proof.split('.');
 return !rest.length&&!!s&&c.verify(null,Buffer.from(b,'base64url'),key,Buffer.from(s,'base64url'))})))"""


@pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')
def test_node_crypto_agrees_on_every_signature():
    run = subprocess.run(['node', '-e', NODE, str(VECTORS)], capture_output=True, text=True, check=True, timeout=30)
    assert json.loads(run.stdout) == [case['result'] not in ('signature', 'format') for case in DATA['cases']]


def sign(claims_text):
    return owner_proof._b64(claims_text.encode()) + '.' + owner_proof._b64(KEY.sign(claims_text.encode()))


def claims(**change):
    return {**VALUES, 'v': 1, 'aud': owner_proof.AUDIENCE, 'iat': 1000, 'exp': 1060, 'proof_id': '5' * 8 + '-5555-4555-8555-' + '5' * 12, **change}


@pytest.mark.parametrize('change', [
    {'exp': 1061}, {'exp': 1000}, {'v': 2}, {'v': True}, {'v': 1.0}, {'turn_id': 3}, {'aud': 'other'}, {'iat': -1}, {'channel': 'model'}, {'proof_id': 'short'},
    {'owner_id': ''}, {'session_id': 'a b'}, {'iat': 1000.0}, {'extra': 1}, {'plan_sha256': 'A' * 64}])
def test_even_a_signed_proof_must_be_well_formed(change):
    with pytest.raises(owner_proof.ProofError, match='claims'):
        owner_proof.verify(KEYS, sign(json.dumps(claims(**change))), EXPECTED, now=1010)


def test_duplicate_fields_and_non_objects_are_refused():
    text = json.dumps(claims())
    for broken, reason in ((text[:-1] + ', "generation": "gen_demo"}', 'claims'), ('{', 'claims'), ('[' * 5000, 'claims'), ('[]', 'key'), ('"x"', 'key'), ('{}', 'key')):
        with pytest.raises(owner_proof.ProofError, match='format' if len(broken) > 1500 else reason):
            owner_proof.verify(KEYS, sign(broken), EXPECTED, now=1010)


def test_issue_refuses_incomplete_or_invented_values_and_every_proof_is_unique():
    assert owner_proof.issue(KEY, **VALUES) != owner_proof.issue(KEY, **VALUES)
    for bad in ({k: v for k, v in VALUES.items() if k != 'turn_id'}, {**VALUES, 'channel': 'model'}, {**VALUES, 'price': 1}):
        with pytest.raises(owner_proof.ProofError):
            owner_proof.issue(KEY, **bad)
    with pytest.raises(owner_proof.ProofError):
        owner_proof.issue(KEY, ttl=61, **VALUES)


def test_server_policy_can_refuse_voice_and_must_check_every_binding():
    proof = owner_proof.issue(KEY, now=1000, **{**VALUES, 'channel': 'voice'})
    with pytest.raises(owner_proof.ProofError, match='channel'):
        owner_proof.verify(KEYS, proof, EXPECTED, now=1010)
    assert owner_proof.verify(KEYS, proof, EXPECTED, now=1010, channels=('panel', 'voice'))['channel'] == 'voice'
    with pytest.raises(TypeError):
        owner_proof.verify(KEYS, proof, {k: v for k, v in EXPECTED.items() if k != 'generation'}, now=1010)


def test_the_model_has_no_way_to_pass_or_ask_for_a_proof():
    text = json.dumps(live_voice.TOOLS)
    assert 'proof' not in text and 'dowod' not in text and 'plan_sha256' not in text


def test_a_proof_never_outlives_its_preview():
    def lifetime(expires):
        return owner_proof.verify(KEYS, owner_proof.issue(KEY, now=1000, preview_expires=expires, **VALUES), EXPECTED, now=1000)['exp']
    assert lifetime(1300) == 1060 and lifetime(1020.9) == 1020
    for late in (1000, 999):
        with pytest.raises(owner_proof.ProofError, match='expired'):
            owner_proof.issue(KEY, now=1000, preview_expires=late, **VALUES)
