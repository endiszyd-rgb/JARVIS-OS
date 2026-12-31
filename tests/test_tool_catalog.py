"""CL-102: one description of every tool, and arguments checked before any handler runs."""
import asyncio
import copy

import pytest

from jarvis import live_voice, tool_catalog
from jarvis.tool_catalog import BY_NAME, CATALOG, changes, checked_args, declarations


def names(tools):
    return [d['name'] for d in tools[0]['functionDeclarations']]


def test_lists_come_from_the_catalog():
    assert names(live_voice.TOOLS) == [n for n in BY_NAME if n not in ("przyjecie_auta", "wlacznik", "czujniki", "warsztat")]
    assert names(declarations(optional=("przyjecie_auta", "wlacznik", "czujniki", "warsztat"))) == list(BY_NAME)
    assert set(BY_NAME) - set(names(declarations(siri=True))) == {'brama', 'tryb_cichy', 'koniec_rozmowy', 'przyjecie_auta', 'wlacznik', 'czujniki', 'warsztat'}
    assert 'wlacznik' in names(declarations(siri=True, optional=('wlacznik', 'przyjecie_auta'))) and 'przyjecie_auta' not in names(declarations(siri=True, optional=('przyjecie_auta',)))
    assert set(live_voice.SILENTABLE) == {'brama', 'ogrzewanie', 'wlacznik', 'dodaj_zadanie', 'zakoncz_zadanie', 'zapamietaj'}
    assert BY_NAME['tryb_cichy']['parameters']['properties']['czynnosc']['enum'] == list(live_voice.SILENTABLE)
    assert all(d['behavior'] == 'BLOCKING' for d in live_voice.TOOLS[0]['functionDeclarations'])


def test_the_model_never_sees_our_own_fields():
    for siri, allowed in ((False, {'name', 'description', 'parameters', 'behavior'}), (True, {'name', 'description', 'parameters'})):
        assert all(set(d) <= allowed for d in declarations(siri)[0]['functionDeclarations'])


def test_what_counts_as_a_change():
    assert {t['name'] for t in CATALOG if changes(t['name'], {})} == {'warsztat', 
        'brama', 'ogrzewanie', 'dodaj_zadanie', 'zakoncz_zadanie', 'zapamietaj', 'naucz_sie', 'zapomnij_zasade', 'przyjecie_auta', 'wlacznik'}
    for name, args, expected in [('brama', {'akcja': 'stan'}, False), ('brama', {'akcja': 'stop'}, False), ('brama', {'akcja': 'uruchom'}, True),
                                 ('brama', {'akcja': ['stop']}, True), ('ogrzewanie', {'akcja': 'stan'}, False), ('ogrzewanie', {'akcja': 'wylacz'}, True),
                                 ('nieznane', {}, False), ('brama', None, True)]:
        assert changes(name, args) is expected
        assert (live_voice.action_signature(name, args) is not None) is expected


@pytest.mark.parametrize('name,args,expected', [
    ('czas', None, {}), ('czas', {'strefa': 'Tokio'}, {}),
    ('szczegoly_zlecenia', {'id': 5.0}, {'id': 5}), ('szczegoly_zlecenia', {'id': None}, {}),
    ('ogrzewanie', {'akcja': 'ustaw', 'temperatura': 19, 'czas_dojscia_min': 30.0}, {'akcja': 'ustaw', 'temperatura': 19, 'czas_dojscia_min': 30}),
    ('brama', {'akcja': 'stop', 'potwierdzone': 'true', 'szybko': 1}, {'akcja': 'stop'}),
    ('brama', {'akcja': 'uruchom', 'potwierdzone': True}, {'akcja': 'uruchom', 'potwierdzone': True})])
def test_good_arguments(name, args, expected):
    out, refusal = checked_args(name, args)
    assert refusal is None and out == expected and all(type(out[k]) is type(v) for k, v in expected.items())


@pytest.mark.parametrize('name,args', [
    ('nieznane', {}), ('czas', ['x']), ('znajdz_zlecenie', {}), ('znajdz_zlecenie', {'fraza': None}), ('znajdz_zlecenie', {'fraza': 5}),
    ('szczegoly_zlecenia', {'id': 'abc'}), ('szczegoly_zlecenia', {'id': True}), ('szczegoly_zlecenia', {'id': 1.5}),
    ('brama', {}), ('brama', {'akcja': 'otwórz'}), ('brama', {'akcja': ['stop']}), ('brama', {'akcja': 'uruchom', 'potwierdzone': 'true'}), ('brama', {'akcja': 'uruchom', 'ktora': 'druga'}),
    ('ogrzewanie', {'akcja': 'wylacz', 'pomieszczenie': 'biuro'}), ('ogrzewanie', {'akcja': 'ustaw', 'temperatura': float('nan')}),
    ('ogrzewanie', {'akcja': 'ustaw', 'temperatura': True}), ('zapamietaj', {'tekst': 'x' * 2001})])
def test_bad_arguments_never_reach_the_handler(name, args):
    reached = []

    async def handler(given):
        reached.append(given)
        return {'ok': True}

    class Provider:
        sent = []

        async def send_tool_response(self, responses):
            self.sent += responses

    async def ignore(kind, payload):
        pass

    provider = Provider()
    asyncio.run(live_voice.Session(provider, {name: handler}, ignore, 60).run_tool('1', name, args))
    if name == 'brama' and args.get('potwierdzone') == 'true':  # Session drops a false confirmation first, so the gate only asks
        assert reached == [{'akcja': 'uruchom'}]
    elif isinstance(args, dict):
        assert not reached and provider.sent[-1]['response']['blad']
    assert checked_args(name, args)[0] is None and checked_args(name, args)[1]


@pytest.mark.parametrize('name,change', [
    ('czas', {'silentable': True}), ('czas', {'level': 'INNE'}), ('czas', {'ryzyko': 1}), ('zapamietaj', {'confirm': 'SPOKEN'}), ('brama', {'siri': True}), ('brama', {'about': 'zadania'}),
    ('brama', {'free': ('otworz_wszystko',)}), ('brama', {'confirm': 'CLICK'}), ('przyjecie_auta', {'confirms': 'dane'}), ('przyjecie_auta', {'confirm': None, 'confirms': None}), ('przyjecie_auta', {'silentable': True}), ('przyjecie_auta', {'siri': True}), ('wlacznik', {'approval': False}), ('brama', {'approval': True}), ('znajdz_zlecenie', {'parameters': {'type': 'OBJECT', 'properties': {}, 'required': ['fraza']}})])
def test_a_mistake_in_the_catalog_is_caught_at_start(name, change):
    catalog = [{**tool, **change} if tool['name'] == name else tool for tool in copy.deepcopy(CATALOG)]
    with pytest.raises(ValueError):
        tool_catalog._validate(catalog)


def test_what_changes_the_same_thing():
    assert tool_catalog.same_thing('dodaj_zadanie', 'zakoncz_zadanie') and tool_catalog.same_thing('naucz_sie', 'zapomnij_zasade')
    assert tool_catalog.same_thing('brama', 'brama') and not tool_catalog.same_thing('brama', 'ogrzewanie')
    assert not tool_catalog.same_thing('zapamietaj', 'dodaj_zadanie') and not tool_catalog.same_thing('nieznane', 'nieznane')
    assert [t['name'] for t in CATALOG if tool_catalog.is_device(t['name'])] == ['brama', 'ogrzewanie', 'wlacznik', 'warsztat']
