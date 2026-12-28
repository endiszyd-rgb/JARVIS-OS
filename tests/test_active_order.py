"""CL-105: "to auto" means the order the owner and JARVIS are talking about; AutoLogika stays read-only."""
import json
import sqlite3

import httpx
import pytest

from jarvis import active_order
from test_live_memory import (FIXTURES, OWNER, autologika_handler, client, connect_autologika, enable, talk)  # noqa: F401


def results(provider):
    return [response for _, response in provider.responses]


def test_pointer_expires_belongs_to_one_autologika_and_survives_bad_data():
    mem = sqlite3.connect(':memory:')
    mem.execute('CREATE TABLE device_config(id TEXT PRIMARY KEY,value TEXT,revision INTEGER,updated REAL)')
    order = {'id': 7, 'make': 'Jeep', 'model': 'Grand\nCherokee', 'plate': 'PO1'}
    assert active_order.load(mem, 'http://a', 1000) is None
    assert active_order.save(mem, order, 'http://a', 1000) == {'id': 7, 'label': 'Jeep Grand Cherokee (PO1)'}
    assert active_order.load(mem, 'http://a', 1000 + active_order.TTL_SECONDS) == {'id': 7, 'label': 'Jeep Grand Cherokee (PO1)'}
    assert active_order.load(mem, 'http://a', 1001 + active_order.TTL_SECONDS) is None
    assert active_order.load(mem, 'http://a', 900) is None        # clock moved back
    assert active_order.load(mem, 'http://other', 1000) is None   # same number, different workshop database
    for broken in ('{', '[]', '{"id": true, "label": "x", "source": "http://a"}', '{"id": 7}'):
        mem.execute("UPDATE device_config SET value=? WHERE id='active_order'", (broken,))
        assert active_order.load(mem, 'http://a', 1000) is None
    assert active_order.clear(mem) is True and active_order.clear(mem) is False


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
    assert unknown == {'blad': 'Nie wiem, o które auto chodzi — podaj rejestrację, markę albo klienta'}
    assert found['zlecenia'][0]['id'] == 2 and parts['zlecenie']['id'] == 2 and parts['czesci']
    assert chosen['aktualne'] == {'id': 1, 'auto': 'Volkswagen Touran (ZPL 12345)', 'opis': 'Diagnostyka braku mocy', 'status': 'diagnoza'}
    assert detail['zlecenie']['id'] == 1

    second, _ = talk(client, [('nad czym pracuję', 'aktualne_zlecenie', {'akcja': 'pokaz'}),
                              ('skończyłem', 'aktualne_zlecenie', {'akcja': 'wyczysc'}),
                              ('nad czym pracuję', 'aktualne_zlecenie', {'akcja': 'pokaz'})])
    assert 'Aktualne zlecenie' in second.system and 'nr 1, Volkswagen Touran (ZPL 12345)' in second.system
    shown, cleared, empty = results(second)
    assert shown['aktualne']['id'] == 1 and cleared == {'wyczyszczono': True} and empty == {'brak': 'Nie ma aktualnego zlecenia'}


def test_ambiguous_search_and_failed_reads_do_not_change_the_current_order(client):  # noqa: F811
    enable(client)
    connect_autologika(client)
    provider, _ = talk(client, [
        ('fabia', 'znajdz_zlecenie', {'fraza': 'Fabia'}),
        ('auta Testowego', 'znajdz_zlecenie', {'fraza': 'Testowy'}),
        ('ustaw 99', 'aktualne_zlecenie', {'akcja': 'ustaw', 'id': 99}),
        ('ustaw bez numeru', 'aktualne_zlecenie', {'akcja': 'ustaw'}),
        ('nad czym pracuję', 'aktualne_zlecenie', {'akcja': 'pokaz'}),
    ])
    _, several, missing, no_id, shown = results(provider)
    assert len(several['zlecenia']) > 1 and missing['blad'].startswith('AutoLogika:') and 'blad' in no_id
    assert shown['aktualne']['id'] == 2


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
    revision = client.get('/api/v1/autologika/connection', headers=OWNER).json()['revision']
    assert client.put('/api/v1/autologika/connection', headers=OWNER, json={'revision': revision, 'config': {
        'enabled': True, 'url': 'http://127.0.0.1:9999', 'pin': ''}}).status_code == 200
    provider, _ = talk(client, [('co z tym autem', 'szczegoly_zlecenia', {})])
    assert 'Aktualne zlecenie (o nim' not in provider.system and 'blad' in results(provider)[0]
