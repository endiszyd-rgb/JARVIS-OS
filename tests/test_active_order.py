"""CL-105: "to auto" means the order the owner and JARVIS are talking about; AutoLogika stays read-only."""
import asyncio
import json
import sqlite3

import httpx
import pytest

from jarvis import active_order
from test_live_memory import (FIXTURES, OWNER, autologika_handler, client, connect_autologika, enable, talk)  # noqa: F401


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
    assert active_order.Pointer().remember(store, JEEP, 'a#1', 'a#1', 1000)['label'] == 'Jeep Grand Cherokee (PO1)'
    end = 1000 + active_order.TTL_SECONDS
    assert active_order.load(store, 'a#1', end)['id'] == 7
    assert [active_order.load(store, *args) for args in (('a#1', end + 1), ('a#1', 900), ('b#1', 1000), ('a#2', 1000))] == [None] * 4
    assert active_order.clear(store, 8) is False and active_order.load(store, 'a#1', 1000)
    for broken in ('{', '[]', '{"id": true, "label": "x", "source": "a#1"}', '{"id": 7}'):
        store.execute("UPDATE device_config SET value=? WHERE id='active_order'", (broken,))
        assert active_order.load(store, 'a#1', 1000) is None
    assert active_order.clear(store) is True and active_order.clear(store) is False


def test_parallel_conversations_keep_their_own_car(store):
    a, b = active_order.Pointer(), active_order.Pointer()
    a.remember(store, {'id': 1}, 's', 's')
    b.remember(store, {'id': 2}, 's', 's')
    assert a.current(store, 's')[0]['id'] == 1 and b.current(store, 's')[0]['id'] == 2
    a.forget()  # nothing leaks back from the other conversation
    assert a.current(store, 's') == (None, False)
    new, inherited = active_order.Pointer().current(store, 's')
    assert new['id'] == 2 and inherited is True


def test_answer_read_from_a_replaced_connection_is_not_remembered(store):
    pointer = active_order.Pointer()
    assert pointer.remember(store, {'id': 1}, 'a#1', 'b#2') is None
    assert pointer.current(store, 'b#2') == (None, False) and active_order.load(store, 'a#1') is None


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
    assert 'Zlecenie z poprzedniej rozmowy' in second.system and 'nr 1, Volkswagen Touran (ZPL 12345)' in second.system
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


def test_failed_choice_keeps_the_current_order(client):  # noqa: F811
    enable(client)
    connect_autologika(client)
    provider, _ = talk(client, [
        ('fabia', 'znajdz_zlecenie', {'fraza': 'Fabia'}),
        ('ustaw 99', 'aktualne_zlecenie', {'akcja': 'ustaw', 'id': 99}),
        ('ustaw bez numeru', 'aktualne_zlecenie', {'akcja': 'ustaw'}),
        ('nad czym pracuję', 'aktualne_zlecenie', {'akcja': 'pokaz'}),
    ])
    _, missing, no_id, shown = results(provider)
    assert missing['blad'].startswith('AutoLogika:') and 'blad' in no_id and shown['aktualne']['id'] == 2


def change_address(c):
    revision = c.get('/api/v1/autologika/connection', headers=OWNER).json()['revision']
    assert c.put('/api/v1/autologika/connection', headers=OWNER, json={'revision': revision, 'config': {
        'enabled': True, 'url': 'http://127.0.0.1:9999', 'pin': ''}}).status_code == 200


def test_connection_changed_while_autologika_answers(client):  # noqa: F811
    enable(client)
    connect_autologika(client)

    async def slow(request):
        if request.url.port == 8787 and request.url.path == '/api/order/1':  # not read by the greeting
            await asyncio.to_thread(change_address, client)
        return autologika_handler(request)

    client.app_ref.state.autologika_transport = httpx.MockTransport(slow)
    provider, _ = talk(client, [('ustaw Tourana', 'aktualne_zlecenie', {'akcja': 'ustaw', 'id': 1}),
                                ('nad czym pracuję', 'aktualne_zlecenie', {'akcja': 'pokaz'})])
    changed, empty = results(provider)
    assert 'zmieniło się w trakcie' in changed['blad'] and empty == {'brak': 'Nie ma aktualnego zlecenia'}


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
    assert 'Zlecenie z poprzedniej rozmowy' not in provider.system and 'blad' in results(provider)[0]
