"""CL-103: Bridge client against a mock that checks every request and answer with the agreed OpenAPI file."""
import asyncio
import copy
from datetime import datetime, timezone
from email.utils import format_datetime
import json
from pathlib import Path
import uuid

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import httpx
from jsonschema import Draft202012Validator, FormatChecker
import pytest
from pydantic import TypeAdapter, ValidationError

from jarvis import bridge, owner_proof

SPEC = json.loads((Path(__file__).parents[1] / 'docs/contracts/bridge-v1.openapi.json').read_text())
KEY = 'k' * 43
OWNER = Ed25519PrivateKey.generate()
NOW = datetime(2027, 1, 4, 10, 0, tzinfo=timezone.utc).timestamp()
MODELS = {'Capability': bridge.Capability, 'CustomerSearchResult': bridge.CustomerSearchResult, 'VehicleSearchResult': bridge.VehicleSearchResult,
          'ResourcesResult': bridge.ResourcesResult, 'SlotResult': bridge.SlotResult, 'Preview': bridge.Preview, 'Receipt': bridge.Receipt,
          'IntakePlan': bridge.IntakePlan, 'Error': bridge.ErrorBody, 'Slot': bridge.Slot}


def media(node):
    return node['content']['application/json']


def problems(schema, value):
    return [e.message for e in Draft202012Validator({**schema, 'components': SPEC['components']}, format_checker=FormatChecker()).iter_errors(value)]


def example(path, method, status):
    return copy.deepcopy(media(SPEC['paths'][path][method]['responses'][str(status)])['example'])


PLAN = media(SPEC['paths']['/intake/preview']['post']['requestBody'])['example']


def run(coro):
    return asyncio.run(coro)


class Mock:
    """A small Bridge: one database, real proof checks, replies validated against the contract."""

    def __init__(self):
        self.operations, self.receipts, self.generation, self.mode = {}, {}, 'gen_demo', 'LAB'
        self.requests, self.hooks, self.now = [], {}, NOW

    def transport(self):
        return httpx.MockTransport(self.handle)

    def client(self, **kw):
        return bridge.BridgeClient('https://autologika.test', KEY, **{'transport': self.transport(), 'clock': lambda: NOW, **kw})

    def error(self, status, code, **extra):
        return status, {'code': code, 'message': 'tekst serwera', 'request_id': str(uuid.uuid4()), 'retryable': False, **extra}

    def handle(self, request):
        path = request.url.path.removeprefix('/bridge/v1')
        template = '/operations/{operation_id}' if path.startswith('/operations/') else path
        body = json.loads(request.content) if request.content else None
        self.requests.append((request.method, path, body, dict(request.headers)))
        operation = SPEC['paths'][template][request.method.lower()]
        if body is not None:
            assert not problems(media(operation['requestBody'])['schema'], body)
        hook = self.hooks.get(path) or self.hooks.get(template)
        result = hook(request, body) if hook else None
        if isinstance(result, Exception):
            raise result
        if isinstance(result, httpx.Response):
            return result
        status, data = result or self.answer(template, path, request, body)
        found = problems(media(operation['responses'][str(status)])['schema'], data)
        assert not found, found
        return httpx.Response(status, json=data, headers={'date': format_datetime(datetime.fromtimestamp(self.now, timezone.utc), usegmt=True)})

    def answer(self, template, path, request, body):
        if request.headers.get('authorization') != 'Bearer ' + KEY:
            return self.error(401, 'UNAUTHENTICATED')
        if path == '/capabilities':
            return 200, {**example(path, 'get', 200), 'generation': self.generation, 'mode': self.mode}
        if request.headers.get('x-bridge-generation') != self.generation:
            return self.error(409, 'GENERATION_CHANGED')
        if path == '/intake/preview':
            preview = example(path, 'post', 200)
            preview.update(operation_id=str(uuid.uuid4()), plan=copy.deepcopy(body), generation=self.generation)
            slot = body['diagnostic_slot']
            preview['display'].update(complaint=body['order']['complaint'], start_at=slot['start_at'], end_at=slot['end_at'])
            if body['customer']['mode'] == 'new':
                preview['display']['customer'] = body['customer']['name']
            if body['vehicle']['mode'] == 'new':
                preview['display']['plate'] = body['vehicle'].get('plate', 'TEST1')
                preview['display']['vehicle'] = ' '.join(filter(None, (body['vehicle']['make'], body['vehicle'].get('model'))))
            preview['plan_sha256'] = bridge.canonical_hash(preview['plan'], preview['display'])
            self.operations[preview['operation_id']] = {'state': 'PREVIEWED', 'preview': preview}
            return 200, preview
        if path == '/intake/commit':
            entry = self.operations.get(body['operation_id'])
            if entry['state'] == 'COMMITTED':
                return 200, {**entry['receipt'], 'replayed': True}
            if entry['state'] == 'EXPIRED':
                return self.error(409, 'STALE_PREVIEW')
            try:
                owner_proof.verify({'owner-1': OWNER.public_key()}, request.headers['x-bridge-confirmation'],
                                   {'operation_id': body['operation_id'], 'plan_sha256': body['plan_sha256'], 'workshop_id': 'workshop_demo',
                                    'provider_id': 'provider_demo', 'generation': self.generation, 'principal_id': 'jarvis_demo'}, now=self.now, channels=('panel', 'voice'))
            except owner_proof.ProofError:
                return self.error(403, 'CONFIRMATION_INVALID')
            receipt = example(path, 'post', 201)
            receipt.update(operation_id=body['operation_id'], plan_sha256=body['plan_sha256'], generation=self.generation)
            entry.update(state='COMMITTED', receipt=receipt)
            return 201, receipt
        if template.startswith('/operations/'):
            key = path.rsplit('/', 1)[1]
            entry = self.operations.get(key)
            if entry is None:
                return self.error(404, 'OPERATION_UNKNOWN')
            if entry['state'] == 'COMMITTED':
                return 200, {'state': 'COMMITTED', 'receipt': entry['receipt']}
            return 200, {'state': entry['state'], 'operation_id': key, **({'preview': entry['preview']} if entry['state'] == 'PREVIEWED' else {})}
        return 200, example(path, request.method.lower(), 200)

    def saved(self):
        return sum(entry['state'] == 'COMMITTED' for entry in self.operations.values())


def proof(preview, **changes):
    return owner_proof.issue(OWNER, now=NOW, **{'kid': 'owner-1', 'workshop_id': 'workshop_demo', 'provider_id': 'provider_demo', 'generation': preview.generation,
                                                 'principal_id': 'jarvis_demo', 'operation_id': preview.operation_id, 'plan_sha256': preview.plan_sha256,
                                                 'owner_id': 'owner_demo', 'session_id': 'session_demo', 'turn_id': 'turn_demo', 'channel': 'panel', **changes})


def plan(**changes):
    data = copy.deepcopy(PLAN)
    for key, value in changes.items():
        data[key] = {**data[key], **value} if key in ('order', 'diagnostic_slot') else value
    return bridge.IntakePlan.model_validate(data)


# --------------------------------------------------------------------------- the types say the same as the contract

def examples():
    for path, methods in SPEC['paths'].items():
        for method, operation in methods.items():
            nodes = [operation['requestBody']] if 'requestBody' in operation else []
            for node in nodes + list(operation['responses'].values()):
                yield media(node)


def test_every_contract_example_is_read():
    checked = 0
    for item in examples():
        name = item['schema'].get('$ref', '').rsplit('/', 1)[-1]
        if name in MODELS:
            assert bridge.dump(MODELS[name].model_validate(item['example'])) == item['example']
            checked += 1
    assert checked > 40
    assert set(SPEC['components']['schemas']['Error']['properties']['code']['enum']) <= set(bridge.MESSAGES)


def mutations(value, path=()):
    """Drop each field, add an unknown one, and put wrong values in every leaf."""
    if isinstance(value, dict):
        yield path + ('dodatkowe',), 'x'
        for key, item in value.items():
            yield path + (key,), ...
            yield from mutations(item, path + (key,))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from mutations(item, path + (index,))
    else:
        for wrong in (None, '', 'x y', 'a' * 5000, 0, -1, 1.5, True, [], '2027-01-05T08:00:00', '2027-13-05T08:00:00Z', '2027-01-05T08:00:00Z\n', 'abc\n'):
            yield path, wrong


@pytest.mark.parametrize('name', sorted(MODELS))
def test_types_accept_and_refuse_the_same_as_the_schema(name):
    schema, seen = {'$ref': f'#/components/schemas/{name}'}, 0
    for item in {json.dumps(x['example'], sort_keys=True) for x in examples() if x['schema'].get('$ref', '').endswith('/' + name)}:
        for path, wrong in mutations(json.loads(item)):
            data = json.loads(item)
            target = data
            for step in path[:-1]:
                target = target[step]
            if wrong is ...:
                del target[path[-1]]
            else:
                target[path[-1]] = wrong
            try:
                MODELS[name].model_validate(data)
                accepted = True
            except ValidationError:
                accepted = False
            if accepted:  # stricter than the schema is fine, looser is not
                assert not problems(schema, data) or wrong is None, (path, wrong)
            elif not problems(schema, data):
                assert isinstance(wrong, str), (path, wrong)
            seen += 1
    assert seen


# --------------------------------------------------------------------------- reading

def test_reads_and_headers():
    mock = Mock()
    client = mock.client(workshop_id='workshop_demo', provider_id='provider_demo')

    async def go():
        return (await client.search_customers('phone', '000000000'), await client.search_vehicles('plate', 'TEST1'), await client.resources(),
                await client.check_slot(plan().diagnostic_slot))
    customers, vehicles, resources, slot = run(go())
    assert customers.matches[0].ref and vehicles.matches[0].ref and resources[0].type == 'BAY' and slot.available in (True, False)
    assert [r[1] for r in mock.requests] == ['/capabilities', '/customers/search', '/vehicles/search', '/calendar/resources', '/calendar/check']
    assert 'x-bridge-generation' not in mock.requests[0][3]
    assert all(r[3]['x-bridge-generation'] == 'gen_demo' for r in mock.requests[1:])


@pytest.mark.parametrize('own', [{'workshop_id': 'inny'}, {'provider_id': 'inny'}])
def test_another_workshop_is_refused(own):
    client = Mock().client(**own)
    with pytest.raises(bridge.BridgeError) as caught:
        run(client.resources())
    assert caught.value.code == 'WRONG_WORKSHOP' and client.capability is None


def test_changed_database_must_be_connected_again():
    mock = Mock()
    client = mock.client()
    run(client.resources())
    mock.generation = 'gen_2'
    with pytest.raises(bridge.BridgeError) as caught:
        run(client.resources())
    assert caught.value.code == 'GENERATION_CHANGED'
    run(client.resources())
    assert client.capability.generation == 'gen_2'


def test_candidates_come_with_the_error():
    mock = Mock()
    candidate = example('/customers/search', 'post', 200)['matches'][0]
    status, data = mock.error(409, 'AMBIGUOUS_MATCH', customer_candidates=[candidate])
    mock.hooks['/intake/preview'] = lambda *_: (status, data)
    with pytest.raises(bridge.BridgeError) as caught:
        run(mock.client().preview(plan()))
    assert caught.value.code == 'AMBIGUOUS_MATCH' and caught.value.customers[0].ref == candidate['ref']
    assert 'tekst serwera' not in str(caught.value)


# --------------------------------------------------------------------------- transport

@pytest.mark.parametrize('response', [
    httpx.Response(200, text='<html>'), httpx.Response(200, json={'a': 1}), httpx.Response(302, headers={'location': 'https://zly.test/'}, json={}),
    httpx.Response(500, text='Traceback'), httpx.Response(200, content=b'x' * (bridge.MAX_RESPONSE_BYTES + 1)), httpx.Response(200, text='[' * 100_000)])
def test_answers_outside_the_contract(response):
    mock = Mock()
    mock.hooks['/capabilities'] = lambda *_: response
    with pytest.raises(bridge.BridgeError) as caught:
        run(mock.client().connect())
    assert caught.value.code == 'INVALID_RESPONSE' and len(mock.requests) == 1


def test_secrets_stay_out_of_errors():
    def broken(request, body):
        return httpx.ConnectError('failed for ' + request.headers['authorization'])
    mock = Mock()
    mock.hooks['/capabilities'] = broken
    client = mock.client()
    with pytest.raises(bridge.BridgeError) as caught:
        run(client.connect())
    error = caught.value
    assert error.code == 'UNREACHABLE' and error.retryable and error.__suppress_context__
    assert KEY not in repr(error) + str(error) + repr(client)


@pytest.mark.parametrize('url,lab,ok', [('http://127.0.0.1:8790', False, True), ('http://192.168.1.10:8790', False, False), ('http://192.168.1.10:8790', True, True),
                                        ('https://warsztat.test', False, True), ('https://u:p@warsztat.test', False, False), ('https://warsztat.test/x', False, False),
                                        ('ftp://warsztat.test', True, False)])
def test_plain_http_only_on_this_computer(url, lab, ok):
    if ok:
        bridge.BridgeClient(url, KEY, lab=lab)
    else:
        with pytest.raises(ValueError):
            bridge.BridgeClient(url, KEY, lab=lab)


# --------------------------------------------------------------------------- preview

def test_preview_is_checked_and_read_from_display():
    preview = run(Mock().client().preview(plan()))
    assert bridge.spoken(preview.display) == ('Klient: Klient testowy. Auto: Demo, numer TEST1. Usterka: Syntetyczny brak mocy. '
                                              'Termin: wtorek, 5 stycznia 2027, od 08:00 do 09:00, Stanowisko testowe. Zapisać?')


def test_hours_are_said_in_warsaw_time():
    shown = bridge.Display(customer='A', vehicle='B', complaint='c', start_at='2027-07-05T06:00:00Z', end_at='2027-07-05T07:30:00Z', bay='S1', mileage_warning='niższy przebieg.')
    assert 'od 08:00 do 09:30' in bridge.spoken(shown) and 'Uwaga: niższy przebieg. Zapisać?' in bridge.spoken(shown)


def tampered(mock, change, rehash=True):
    def hook(request, body):
        _, data = mock.answer('/intake/preview', '/intake/preview', request, body)
        change(data)
        if rehash:
            data['plan_sha256'] = bridge.canonical_hash(data['plan'], data['display'])
        return 200, data
    mock.hooks['/intake/preview'] = hook
    return mock.client()


@pytest.mark.parametrize('change,rehash,code', [
    (lambda d: d['display'].update(customer='Kto inny'), False, 'INVALID_RESPONSE'),
    (lambda d: d.update(generation='gen_inna'), True, 'INVALID_RESPONSE'),
    (lambda d: d['plan']['order'].update(complaint='Inna usterka'), True, 'PREVIEW_MISMATCH'),
    (lambda d: d['plan']['order'].update(priority='PILNY'), True, 'PREVIEW_MISMATCH'),
    (lambda d: d['plan']['order'].update(mileage=1), True, 'PREVIEW_MISMATCH'),
    (lambda d: d['plan']['customer'].update(ref='customer_inny'), True, 'PREVIEW_MISMATCH'),
    (lambda d: d['plan']['diagnostic_slot'].update(start_at='2027-01-05T08:00:00Z'), True, 'PREVIEW_MISMATCH'),
    (lambda d: d['display'].update(start_at='2027-01-05T08:00:00Z'), True, 'PREVIEW_MISMATCH'),
    (lambda d: d['display'].update(complaint='Inna usterka'), True, 'PREVIEW_MISMATCH')])
def test_changed_preview_is_never_shown(change, rehash, code):
    with pytest.raises(bridge.BridgeError) as caught:
        run(tampered(Mock(), change, rehash).preview(plan()))
    assert caught.value.code == code


def test_tidied_text_is_the_same_plan():
    new = plan(customer={'mode': 'new', 'name': 'Jan  Testowy ', 'phone': '000 000 000'}, vehicle={'mode': 'new', 'make': 'Demo', 'plate': 'po 1test', 'vin': 'W' * 17})

    def tidy(d):
        d['plan']['customer'].update(name='Jan Testowy', phone='000000000')
        d['plan']['vehicle'].update(plate='PO1TEST')
        d['plan']['diagnostic_slot'].update(start_at='2027-01-05T07:00:00Z', end_at='2027-01-05T08:00:00Z')
        d['display'].update(customer='Jan Testowy', plate='PO1TEST', vin_hint='WWWW')
    run(tampered(Mock(), tidy).preview(new))
    for wrong in ({'customer': 'Jan Inny'}, {'plate': 'PO2TEST'}, {'vin_hint': 'XXXX'}, {'vehicle': 'Ford Transit'}, {'vehicle': 'Demo Transit'}):
        with pytest.raises(bridge.BridgeError):
            run(tampered(Mock(), lambda d: d['display'].update(wrong)).preview(new))


def test_similar_complaints_are_not_the_same():
    with pytest.raises(bridge.BridgeError):
        run(tampered(Mock(), lambda d: (d['plan']['order'].update(complaint='Błąd 15'), d['display'].update(complaint='Błąd 15'))).preview(plan(order={'complaint': 'Błąd 1-5'})))


def test_read_only_bridge_gets_no_intake():
    mock = Mock()
    mock.mode = 'READ_ONLY'
    with pytest.raises(bridge.BridgeError) as caught:
        run(mock.client().preview(plan()))
    assert caught.value.code == 'NOT_ALLOWED' and len(mock.requests) == 1


# --------------------------------------------------------------------------- commit

def commit(mock, before=None, **proof_changes):
    client = mock.client()

    async def go():
        preview = await client.preview(plan())
        if before:
            before(client, preview)
        return client, preview, await client.commit(preview, proof(preview, **proof_changes))
    return run(go())


def test_saved_once_with_a_real_proof():
    mock = Mock()
    client, preview, outcome = commit(mock)
    assert outcome.state == 'saved' and outcome.receipt.order.order_number == 42 and mock.saved() == 1
    again = run(client.commit(preview, proof(preview)))
    assert again.state == 'saved' and again.receipt.replayed and mock.saved() == 1


def test_wrong_proof_saves_nothing():
    mock = Mock()
    _, _, outcome = commit(mock, plan_sha256='0' * 64)
    assert outcome.state == 'not_saved' and outcome.error.code == 'CONFIRMATION_INVALID' and mock.saved() == 0


def lost(mock, save, failure):
    def hook(request, body):
        if save:
            mock.answer('/intake/commit', '/intake/commit', request, body)
        return failure
    mock.hooks['/intake/commit'] = hook


@pytest.mark.parametrize('failure', [httpx.ReadTimeout('x'), httpx.Response(200, text='uszkodzone'), httpx.Response(500, text='x')])
@pytest.mark.parametrize('save,state', [(True, 'saved'), (False, 'not_saved')])
def test_lost_answer_is_looked_up_not_repeated(failure, save, state):
    mock = Mock()
    lost(mock, save, failure)
    _, preview, outcome = commit(mock)
    assert outcome.state == state and [r[1] for r in mock.requests].count('/intake/commit') == 1
    assert mock.requests[-1][1] == '/operations/' + preview.operation_id


def test_no_answer_at_all_is_unknown():
    mock = Mock()
    lost(mock, True, httpx.ReadTimeout('x'))
    mock.hooks['/operations/{operation_id}'] = lambda *_: httpx.ConnectError('x')
    client, preview, outcome = commit(mock)
    assert outcome.state == 'unknown' and outcome.receipt is None and outcome.error.code == 'UNREACHABLE'
    mock.hooks.clear()
    assert run(client.resolve(preview)).state == 'saved'
    assert run(mock.client().resolve(preview)).state == 'saved'  # after a restart of JARVIS


def test_restart_while_the_bridge_is_still_down_is_unknown():
    mock = Mock()
    lost(mock, True, httpx.ReadTimeout('x'))
    mock.hooks['/operations/{operation_id}'] = lambda *_: httpx.ConnectError('x')
    _, preview, _ = commit(mock)
    mock.hooks['/capabilities'] = lambda *_: httpx.ConnectError('x')
    outcome = run(mock.client().resolve(preview))
    assert outcome.state == 'unknown' and outcome.error.code == 'UNREACHABLE'
    wrong = run(mock.client(workshop_id='inny').resolve(preview))
    assert wrong.state == 'unknown'
    mock.hooks.clear()
    assert run(mock.client().resolve(preview)).state == 'saved'


def test_forgotten_operation_is_unknown_not_unsaved():
    mock = Mock()
    _, _, outcome = commit(mock, lambda c, p: lost(mock, False, httpx.ReadTimeout('x')) or mock.operations.clear())
    assert outcome.state == 'unknown'


def test_expired_operation_allows_a_new_preview():
    mock = Mock()
    _, _, outcome = commit(mock, lambda c, p: mock.operations[p.operation_id].update(state='EXPIRED'))
    assert outcome.state == 'expired' and outcome.error.code == 'STALE_PREVIEW'


def test_database_changed_before_or_during_commit():
    mock = Mock()
    _, _, outcome = commit(mock, lambda c, p: setattr(mock, 'generation', 'gen_2'))
    assert outcome.state == 'unknown' and outcome.error.code == 'GENERATION_CHANGED' and mock.saved() == 0
    preview = run(Mock().client().preview(plan()))
    client = mock.client()
    run(client.connect())
    sent = len(mock.requests)
    with pytest.raises(bridge.BridgeError):
        run(client.commit(preview, 'x'))
    assert len(mock.requests) == sent and run(client.resolve(preview)).state == 'unknown'


@pytest.mark.parametrize('change', [{'operation_id': '44444444-4444-4444-8444-444444444444'}, {'plan_sha256': '0' * 64}, {'workshop_id': 'inny'}, {'provider_id': 'inny'}, {'generation': 'inna'}])
def test_foreign_receipt_is_not_a_success(change):
    mock = Mock()

    def hook(request, body):
        status, data = mock.answer('/intake/commit', '/intake/commit', request, body)
        return status, {**data, **change}
    mock.hooks['/intake/commit'] = hook
    mock.hooks['/operations/{operation_id}'] = lambda r, b: (200, {'state': 'COMMITTED', 'receipt': {**next(iter(mock.operations.values()))['receipt'], **change}})
    assert commit(mock)[2].state == 'unknown'


@pytest.mark.parametrize('shift,ok', [(-60, False), (60, False), (-20, True), (20, True)])
def test_clock_difference_stops_before_sending(shift, ok):
    mock = Mock()
    client = mock.client()
    mock.now = NOW + shift
    preview = run(client.preview(plan()))
    if ok:
        assert run(client.commit(preview, proof(preview))).state == 'saved'
    else:
        with pytest.raises(bridge.BridgeError) as caught:
            run(client.commit(preview, proof(preview)))
        assert caught.value.code == 'CLOCK_SKEW' and mock.requests[-1][1] == '/intake/preview'


def test_duplicate_points_to_the_existing_order():
    mock = Mock()
    mock.hooks['/intake/preview'] = lambda *_: mock.error(409, 'DUPLICATE_RECENT', existing_order={'ref': 'order_1', 'order_number': 7, 'label': 'Demo'})
    with pytest.raises(bridge.BridgeError) as caught:
        run(mock.client().preview(plan()))
    assert caught.value.existing_order.order_number == 7
