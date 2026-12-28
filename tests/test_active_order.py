"""CL-105: "to auto" means the order the owner and JARVIS are talking about; AutoLogika stays read-only."""
import asyncio
import contextlib
import json
import sqlite3

import httpx
import pytest

from jarvis import active_order
from test_live_memory import (FIXTURES, OWNER, PIN, ToolScript, autologika_handler, client, connect_autologika, enable, talk)  # noqa: F401


def results(provider):
    return [response for _, response in provider.responses]


@pytest.fixture
def store():
    c = sqlite3.connect(':memory:')
    c.execute('CREATE TABLE device_config(id TEXT PRIMARY KEY,value TEXT,revision INTEGER,updated REAL)')
    return c


JEEP = {'id': 7, 'make': 'Jeep', 'model': 'Grand\nCherokee', 'plate': 'PO1'}


def test_stored_pointer_expires_belongs_to_one_connection_and_survives_bad_data(store):
    assert active_order.load(store, 'a#1', 1000) is None
    value = active_order.Pointer().remember(store, JEEP, 'a#1', 1000)
    assert value['label'] == 'Jeep Grand Cherokee (PO1)'
    end = 1000 + active_order.TTL_SECONDS
    assert active_order.load(store, 'a#1', end)['id'] == 7
    assert [active_order.load(store, *args) for args in (('a#1', end + 1), ('a#1', 900), ('b#1', 1000), ('a#2', 1000))] == [None] * 4
    assert active_order.clear(store, {**value, 'id': 8}) is False and active_order.load(store, 'a#1', 1000)
    for broken in ('{', '[]', '{"id": true, "label": "x", "source": "a#1"}', '{"id": 7}'):
        store.execute("UPDATE device_config SET value=? WHERE id='active_order'", (broken,))
        assert active_order.load(store, 'a#1', 1000) is None
    assert active_order.clear(store, value) is True and active_order.clear(store, value) is False


def test_parallel_conversations_keep_the_car_they_started_with(store):
    def start():
        return active_order.Pointer(active_order.load(store, 's'))
    empty = start()
    empty_other = start()
    empty_other.remember(store, {'id': 1}, 's')
    assert empty.current('s') is None                     # started without a car: does not inherit one later
    x, y = start(), start()
    y.remember(store, {'id': 2}, 's')
    assert x.current('s')['id'] == 1 and x.inherited and y.current('s')['id'] == 2 and not y.inherited
    x.remember(store, {'id': 1}, 's', chosen=False)
    assert x.inherited                                    # only read again, still needs naming the car aloud
    x.remember(store, {'id': 1}, 's')
    assert not x.inherited
    x.forget()
    assert x.current('s') is None and y.current('s')['id'] == 2


def test_released_order_clears_only_the_same_order_of_the_same_connection(store):
    active_order.Pointer().remember(store, {'id': 5}, 'new#2')
    late = active_order.Pointer()
    assert late.remember(store, {'id': 5, 'status': 'WYDANE'}, 'old#1') is None
    assert active_order.load(store, 'new#2')['id'] == 5
    late.remember(store, {'id': 5, 'status': 'WYDANE'}, 'new#2')
    assert active_order.load(store, 'new#2') is None


def test_this_car_works_within_and_between_conversations(client):  # noqa: F811
    enable(client)
    connect_autologika(client)
    provider, _ = talk(client, [
        ('co z tym autem', 'szczegoly_zlecenia', {}),
        ('znajdź fabię', 'znajdz_zlecenie', {'fraza': 'Fabia'}),
        ('a jakie ma części', 'szczegoly_zlecenia', {}),
        ('pracuję teraz przy Tourana', 'aktualne_zlecenie', {'akcja': 'ustaw', 'id': 1.0}),
        ('co z tym autem', 'szczegoly_zlecenia', {}),
    ])
    unknown, found, parts, chosen, detail = results(provider)
    assert 'z_poprzedniej_rozmowy' not in parts
    assert unknown == {'blad': 'Nie wiem, o które auto chodzi — podaj rejestrację, markę albo klienta'}
    assert found['zlecenia'][0]['id'] == 2 and parts['zlecenie']['id'] == 2 and parts['czesci']
    assert chosen['aktualne'] == {'id': 1, 'auto': 'Volkswagen Touran (ZPL 12345)', 'opis': 'Diagnostyka braku mocy', 'status': 'diagnoza'}
    assert detail['zlecenie']['id'] == 1

    second, _ = talk(client, [('nad czym pracuję', 'aktualne_zlecenie', {'akcja': 'pokaz'}),
                              ('skończyłem', 'aktualne_zlecenie', {'akcja': 'wyczysc'}),
                              ('nad czym pracuję', 'aktualne_zlecenie', {'akcja': 'pokaz'})])
    assert 'nr 1, Volkswagen Touran (ZPL 12345) — z poprzedniej rozmowy' in second.system
    shown, cleared, empty = results(second)
    assert shown['aktualne']['id'] == 1 and shown['z_poprzedniej_rozmowy'] and cleared == {'wyczyszczono': True} and empty == {'brak': 'Nie ma aktualnego zlecenia'}


@pytest.mark.parametrize('phrase', ['Testowy', 'Lamborghini'])
def test_naming_another_car_without_a_single_match_drops_the_previous_one(client, phrase):  # noqa: F811
    enable(client)
    connect_autologika(client)
    provider, _ = talk(client, [
        ('fabia', 'znajdz_zlecenie', {'fraza': 'Fabia'}),
        ('inne auto', 'znajdz_zlecenie', {'fraza': phrase}),
        ('co z tym autem', 'szczegoly_zlecenia', {}),
        ('nad czym pracuję', 'aktualne_zlecenie', {'akcja': 'pokaz'}),
    ])
    assert 'blad' in results(provider)[2] and results(provider)[3] == {'brak': 'Nie ma aktualnego zlecenia'}


@pytest.mark.parametrize('name,args', [('aktualne_zlecenie', {'akcja': 'ustaw', 'id': 99}), ('aktualne_zlecenie', {'akcja': 'ustaw'}),
                                       ('szczegoly_zlecenia', {'id': 99})])
def test_failed_choice_of_another_car_does_not_fall_back_to_the_previous_one(client, name, args):  # noqa: F811
    enable(client)
    connect_autologika(client)
    provider, _ = talk(client, [('fabia', 'znajdz_zlecenie', {'fraza': 'Fabia'}), ('tamto drugie', name, args),
                                ('co z tym autem', 'szczegoly_zlecenia', {})])
    assert 'blad' in results(provider)[1] and results(provider)[2]['blad'].startswith('Nie wiem, o które auto')


def test_temporary_failure_of_the_same_car_keeps_it(client):  # noqa: F811
    enable(client)
    connect_autologika(client)
    talk(client, [('touran', 'szczegoly_zlecenia', {'id': 1})])
    failures = [1]

    def flaky(request):
        if request.url.path == '/api/order/1' and failures:
            failures.pop()
            return httpx.Response(503)
        return autologika_handler(request)

    client.app_ref.state.autologika_transport = httpx.MockTransport(flaky)
    provider, _ = talk(client, [('co z tym autem', 'szczegoly_zlecenia', {}), ('a teraz', 'szczegoly_zlecenia', {}),
                                ('i jeszcze', 'szczegoly_zlecenia', {})])
    failed, again, third = results(provider)
    assert 'blad' in failed and again['zlecenie']['id'] == 1 and again['z_poprzedniej_rozmowy'] and third['z_poprzedniej_rozmowy']


def change_address(c):
    revision = c.get('/api/v1/autologika/connection', headers=OWNER).json()['revision']
    assert c.put('/api/v1/autologika/connection', headers=OWNER, json={'revision': revision, 'config': {
        'enabled': True, 'url': 'http://127.0.0.1:9999', 'pin': ''}}).status_code == 200


@pytest.mark.parametrize('name,args,path', [
    ('aktualne_zlecenie', {'akcja': 'ustaw', 'id': 1}, '/api/order/1'),
    ('szczegoly_zlecenia', {'id': 1}, '/api/order/1'),
    ('znajdz_zlecenie', {'fraza': 'Touran'}, '/api/orders'),
    ('znajdz_zlecenie', {'fraza': 'Lamborghini'}, '/api/orders')])
def test_connection_changed_while_autologika_answers(client, name, args, path):  # noqa: F811
    enable(client)
    connect_autologika(client)
    reads = []

    async def slow(request):
        reads.append(request.url.path)
        # the greeting reads the list once by itself; the change comes during the tool's own request
        if request.url.port == 8787 and request.url.path == path and reads.count(path) == (2 if path == '/api/orders' else 1):
            await asyncio.to_thread(change_address, client)
        return autologika_handler(request)

    client.app_ref.state.autologika_transport = httpx.MockTransport(slow)
    provider, _ = talk(client, [('to auto', name, args), ('nad czym pracuję', 'aktualne_zlecenie', {'akcja': 'pokaz'})])
    changed, empty = results(provider)
    assert changed == {'blad': 'AutoLogika: połączenie zmieniło się w trakcie, wyszukaj auto ponownie'}
    assert empty == {'brak': 'Nie ma aktualnego zlecenia'}


CHANGED = {'blad': 'AutoLogika: połączenie zmieniło się w trakcie, wyszukaj auto ponownie'}


@pytest.mark.parametrize('searched', [False, True])
@pytest.mark.parametrize('name,args', [('szczegoly_zlecenia', {}), ('szczegoly_zlecenia', {'id': 1}),
                                       ('aktualne_zlecenie', {'akcja': 'pokaz'}), ('aktualne_zlecenie', {'akcja': 'ustaw', 'id': 1})])
def test_connection_changed_after_choosing_the_car_but_before_reading_it(client, tmp_path, monkeypatch, name, args, searched):  # noqa: F811
    """Both workshops have an order 1; the number of the first must never be asked for in the second, not even when a
    parallel search has just read the new list (``searched``)."""
    enable(client)
    connect_autologika(client)
    asked = []

    def workshops(request):
        asked.append((request.url.port, request.url.path))
        return autologika_handler(request)

    client.app_ref.state.autologika_transport = httpx.MockTransport(workshops)
    current, armed = active_order.Pointer.current, []

    def barrier(self, source, now=None):
        value = current(self, source, now)
        if value and armed:
            armed.pop()
            # exactly between taking the number and starting the request; this runs on the server's own loop, so no HTTP
            with contextlib.closing(sqlite3.connect(tmp_path / 'live.db')) as db, db:
                db.execute("UPDATE device_config SET value=replace(value,':8787',':9999'),revision=revision+1 WHERE id='autologika'")
                revision = db.execute("SELECT revision FROM device_config WHERE id='autologika'").fetchone()[0]
            if searched:
                self.numbers_from = f'http://127.0.0.1:9999#{revision}'
        return value

    def arm(self, *a, **k):
        value = remember(self, *a, **k)
        armed.append(1)
        return value

    remember = active_order.Pointer.remember
    monkeypatch.setattr(active_order.Pointer, 'remember', arm)
    monkeypatch.setattr(active_order.Pointer, 'current', barrier)
    provider, _ = talk(client, [('touran', 'aktualne_zlecenie', {'akcja': 'ustaw', 'id': 1}), ('co z tym autem', name, args)])
    assert results(provider)[1] == CHANGED
    assert (9999, '/api/order/1') not in asked


def test_a_number_from_the_old_connection_is_refused_until_a_new_search(client):  # noqa: F811
    enable(client)
    connect_autologika(client)
    changes = [1]

    async def change_after_search(request):
        response = autologika_handler(request)
        if request.url.path == '/api/order/1' and changes:
            changes.pop()
            await asyncio.to_thread(change_address, client)
        return response

    client.app_ref.state.autologika_transport = httpx.MockTransport(change_after_search)
    provider, _ = talk(client, [('nr 1', 'szczegoly_zlecenia', {'id': 1}), ('nr 1', 'szczegoly_zlecenia', {'id': 1}),
                                ('nr 1', 'aktualne_zlecenie', {'akcja': 'ustaw', 'id': 1}),
                                ('touran', 'znajdz_zlecenie', {'fraza': 'Touran'}), ('nr 1', 'szczegoly_zlecenia', {'id': 1})])
    first, repeated, chosen, found, detail = results(provider)
    assert first == repeated == chosen == CHANGED and found['zlecenia'][0]['id'] == 1 and detail['zlecenie']['id'] == 1


def test_connection_changed_between_the_last_check_and_saving(client, monkeypatch):  # noqa: F811
    enable(client)
    connect_autologika(client)
    changes = []
    from jarvis import autologika as adapter_module
    original = adapter_module.load_connection

    def load(c):
        stored, revision = original(c)
        if c.in_transaction:  # only the check made together with the write
            changes.append(1)
            return stored, revision + 1
        return stored, revision

    monkeypatch.setattr(adapter_module, 'load_connection', load)
    provider, _ = talk(client, [('ustaw', 'aktualne_zlecenie', {'akcja': 'ustaw', 'id': 1}), ('pokaż', 'aktualne_zlecenie', {'akcja': 'pokaz'})])
    assert changes and results(provider) == [CHANGED, {'brak': 'Nie ma aktualnego zlecenia'}]


@pytest.mark.parametrize('change', [{'status': 'WYDANE'}, {'archived_at': '2026-12-28 10:00:00'}])
def test_released_order_stops_being_current(client, change):  # noqa: F811
    enable(client)
    connect_autologika(client)
    talk(client, [('fabia', 'szczegoly_zlecenia', {'id': 2})])

    def released(request):
        assert request.method == 'GET'
        data = json.loads((FIXTURES / 'order_2.json').read_text(encoding='utf-8'))
        data['order'].update(change)
        return httpx.Response(200, json=data) if request.url.path == '/api/order/2' else autologika_handler(request)

    client.app_ref.state.autologika_transport = httpx.MockTransport(released)
    provider, _ = talk(client, [('nad czym pracuję', 'aktualne_zlecenie', {'akcja': 'pokaz'}),
                                ('a teraz', 'aktualne_zlecenie', {'akcja': 'pokaz'})])
    closed, empty = results(provider)
    assert closed['zlecenie_zamkniete'] == 'Skoda Fabia (PO12345)' and empty == {'brak': 'Nie ma aktualnego zlecenia'}


def test_another_autologika_address_forgets_the_order(client):  # noqa: F811
    enable(client)
    connect_autologika(client)
    talk(client, [('fabia', 'szczegoly_zlecenia', {'id': 2})])
    change_address(client)
    provider, _ = talk(client, [('co z tym autem', 'szczegoly_zlecenia', {})])
    assert 'Aktualne zlecenie (' not in provider.system and 'blad' in results(provider)[0]


def test_siri_thread_keeps_its_car_when_another_device_changes_it(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from jarvis.main import create_app
    from tests.test_phone_assistant import ask, enable_live, gemini
    from tests.test_voice_ask import KEY, OWNER as KEY_HEADER, account_with_2fa
    monkeypatch.setenv('JARVIS_REMOTE_ACCESS', 'true')
    app = create_app(tmp_path / 'siri.db', KEY)
    app.state.autologika_transport = httpx.MockTransport(autologika_handler)
    with TestClient(app, base_url='http://127.0.0.1:17321') as c:
        enable_live(c)
        saved = c.put('/api/v1/autologika/connection', headers=KEY_HEADER, json={'revision': 0, 'config': {
            'enabled': True, 'url': 'http://127.0.0.1:8787', 'pin': PIN}})
        assert saved.status_code == 200 and saved.json()['revision'] == 1
        token = c.post('/api/v1/auth/device-keys', headers=account_with_2fa(c), json={'name': 'AirPods', 'assistant': True}).json()['token']
        source = 'http://127.0.0.1:8787#1'

        def elsewhere(order):
            with sqlite3.connect(tmp_path / 'siri.db') as db:
                active_order.Pointer().remember(db, order, source)

        elsewhere({'id': 1, 'make': 'Volkswagen', 'model': 'Touran'})
        call = [{'functionCall': {'name': 'szczegoly_zlecenia', 'args': {}}}]
        google = gemini([{'text': 'Słucham.'}], call, [{'text': 'Touran.'}])
        app.state.text_agent_transport = httpx.MockTransport(google)
        assert ask(c, token, 'jesteś tam').json()['kind'] == 'assistant'
        elsewhere({'id': 2, 'make': 'Skoda', 'model': 'Fabia'})
        ask(c, token, 'co z tym autem')
        for body in google.bodies:
            system = body['systemInstruction']['parts'][0]['text']
            assert 'nr 1, Volkswagen Touran' in system and 'Skoda Fabia' not in system
        result = google.bodies[2]['contents'][-1]['parts'][0]['functionResponse']['response']
        assert result['zlecenie']['id'] == 1 and result['z_poprzedniej_rozmowy']


SHOW = ('i co teraz', 'aktualne_zlecenie', {'akcja': 'pokaz'})


@pytest.mark.parametrize('late', [('szczegoly_zlecenia', {}), ('szczegoly_zlecenia', {'id': 1}), ('aktualne_zlecenie', {'akcja': 'pokaz'}), ('aktualne_zlecenie', {'akcja': 'ustaw', 'id': 1})])
@pytest.mark.parametrize('newer,left', [(('aktualne_zlecenie', {'akcja': 'wyczysc'}), None), (('aktualne_zlecenie', {'akcja': 'ustaw', 'id': 2}), 2),
                                        (('szczegoly_zlecenia', {'id': 2}), 2), (('znajdz_zlecenie', {'fraza': 'Fabia'}), 2)])
def test_a_late_answer_does_not_bring_back_the_car_the_owner_left(client, tmp_path, monkeypatch, late, newer, left):  # noqa: F811
    """The model may run commands in parallel: the earlier one is still waiting for AutoLogika when the owner moves on."""
    enable(client)
    connect_autologika(client)
    state = {'reads': 0, 'done': False}

    async def slow(request):
        if request.url.path == '/api/order/1':
            state['reads'] += 1
            if state['reads'] == 2:
                provider = ToolScript.instances[-1]
                await provider.queue.put(('tool_call', 'parallel', *newer))
                async with asyncio.timeout(5):
                    while not state['done']:
                        await asyncio.sleep(0.01)
        return autologika_handler(request)

    respond = ToolScript.send_tool_response

    async def send_tool_response(self, responses):
        if responses[0]['id'] == 'parallel':
            assert 'blad' not in responses[0]['response']
            state['done'] = True
        else:
            await respond(self, responses)

    monkeypatch.setattr(ToolScript, 'send_tool_response', send_tool_response)
    client.app_ref.state.autologika_transport = httpx.MockTransport(slow)
    provider, _ = talk(client, [('touran', 'aktualne_zlecenie', {'akcja': 'ustaw', 'id': 1}), ('a to auto', *late), SHOW])
    first, answered, shown = results(provider)
    assert state['done'] and 'blad' not in answered
    assert shown.get('aktualne', {}).get('id') == left
    with contextlib.closing(sqlite3.connect(tmp_path / 'live.db')) as db:
        row = db.execute("SELECT value FROM device_config WHERE id='active_order'").fetchone()
    assert (json.loads(row[0])['id'] if row else None) == left


def test_an_earlier_command_cannot_forget_a_newer_choice(store):
    pointer = active_order.Pointer()
    earlier, newer = pointer.begin(), pointer.begin()
    pointer.remember(store, JEEP, 'a#1', turn=newer)
    pointer.forget(earlier)
    assert pointer.value['id'] == JEEP['id']
    assert pointer.remember(store, {'id': 99}, 'a#1', turn=earlier)['id'] == 99 and pointer.value['id'] == JEEP['id']
    pointer.forget(newer)
    assert pointer.value is None


@pytest.mark.parametrize('phrase', ['Lamborghini', 'Testowy'])  # nothing found, several found
def test_an_abandoned_car_does_not_come_back_in_the_next_conversation(client, phrase):  # noqa: F811
    enable(client)
    connect_autologika(client)
    talk(client, [('touran', 'aktualne_zlecenie', {'akcja': 'ustaw', 'id': 1}), ('a tamto', 'znajdz_zlecenie', {'fraza': phrase})])
    provider, _ = talk(client, [SHOW])
    assert results(provider) == [{'brak': 'Nie ma aktualnego zlecenia'}] and 'Touran' not in provider.system


def test_leaving_a_car_keeps_what_another_conversation_saved(store):
    mine, other = active_order.Pointer(), active_order.Pointer()
    mine.remember(store, JEEP, 'a#1')
    other.remember(store, {'id': 99, 'make': 'Inny'}, 'a#1')
    mine.discard(store, mine.forget())
    assert active_order.load(store, 'a#1')['id'] == 99
    other.discard(store, {**other.value})  # chosen again before the removal ran
    assert active_order.load(store, 'a#1')['id'] == 99


def test_an_old_connection_answering_late_keeps_the_new_choice(client):  # noqa: F811
    enable(client)
    connect_autologika(client)
    state = {'reads': 0, 'done': False}

    async def slow(request):
        if request.url.path == '/api/order/1':
            state['reads'] += 1
            if state['reads'] == 1:
                await asyncio.to_thread(change_address, client)
                provider = ToolScript.instances[-1]
                await provider.queue.put(('tool_call', 'parallel', 'znajdz_zlecenie', {'fraza': 'Fabia'}))
                async with asyncio.timeout(5):
                    while not state['done']:
                        await asyncio.sleep(0.01)
        return autologika_handler(request)

    respond = ToolScript.send_tool_response

    async def send_tool_response(self, responses):
        if responses[0]['id'] == 'parallel':
            state['done'] = True
        else:
            await respond(self, responses)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(ToolScript, 'send_tool_response', send_tool_response)
        client.app_ref.state.autologika_transport = httpx.MockTransport(slow)
        provider, _ = talk(client, [('nr 1', 'szczegoly_zlecenia', {'id': 1}), SHOW])
    late, shown = results(provider)
    assert late == CHANGED and shown['aktualne']['id'] == 2
