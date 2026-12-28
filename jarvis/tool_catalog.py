"""CL-102: the single description of every tool the voice model may use.

What a tool is called, which arguments it takes, what it may change, whether the owner has to confirm it, whether it can
be done silently and whether Siri may use it are written once, here. ``live_voice`` and ``text_agent`` derive their lists
from it, and ``checked_args`` refuses a call that does not fit before any handler runs.

Levels: READ looks something up; CONVERSATION changes only this conversation or how JARVIS speaks; NOTE writes to the owner's own
notes, tasks and rules in JARVIS; PHYSICAL moves something in the workshop. Writing to AutoLogika has no level yet:
it needs a signed owner's proof (CL-106), so adding it must be a deliberate change here.
"""
import math

READ, CONVERSATION, NOTE, PHYSICAL = 'READ', 'CONVERSATION', 'NOTE', 'PHYSICAL'
SPOKEN = 'SPOKEN'  # a clear "tak" transcribed after the question, checked by live_voice.Session, never by the model's flag
MAX_TEXT = 2000
# 'free': values of ``akcja`` that change nothing or must never be held back (stopping the gate).
# 'about': what several tools change together, e.g. adding and closing a task; without it a tool stands alone.
_FIELDS = {'name', 'description', 'parameters', 'level', 'free', 'confirm', 'silentable', 'siri', 'about'}
_TYPES = {'STRING', 'INTEGER', 'NUMBER', 'BOOLEAN'}

CATALOG = (
    {'name': 'brama', 'level': PHYSICAL, 'free': ('stan', 'stop'), 'confirm': SPOKEN, 'silentable': True, 'siri': False,
     'description': 'Stan bramy warsztatu albo polecenie dla niej. Brama jednoprzyciskowa: akcja "uruchom".',
     'parameters': {'type': 'OBJECT', 'properties': {
         'akcja': {'type': 'STRING', 'enum': ['stan', 'uruchom', 'otworz', 'zamknij', 'stop']},
         'potwierdzone': {'type': 'BOOLEAN', 'description': 'true tylko po wyraźnym potwierdzeniu właściciela'}},
         'required': ['akcja']}},
    {'name': 'plan_dnia', 'level': READ,
     'description': 'Dzisiejsze zlecenia i odbiory z AutoLogiki (prawdziwe dane warsztatu).'},
    {'name': 'czesci_do_zamowienia', 'level': READ,
     'description': 'Części do zamówienia według AutoLogiki.'},
    {'name': 'pytanie_z_internetu', 'level': READ,
     'description': 'Wyszukuje w internecie dane techniczne lub aktualne informacje i zwraca odpowiedź ze źródłami.',
     'parameters': {'type': 'OBJECT', 'properties': {'pytanie': {'type': 'STRING'}}, 'required': ['pytanie']}},
    {'name': 'czas', 'level': READ,
     'description': 'Aktualna data i godzina w Polsce.'},
    {'name': 'zapamietaj', 'level': NOTE, 'silentable': True,
     'description': 'Zapisuje informację w pamięci długoterminowej JARVIS-a. Tylko na wyraźną prośbę właściciela.',
     'parameters': {'type': 'OBJECT', 'properties': {'tekst': {'type': 'STRING', 'description': 'Krótka, samodzielna informacja do zapamiętania'}},
                    'required': ['tekst']}},
    {'name': 'szukaj_w_pamieci', 'level': READ,
     'description': 'Przeszukuje pamięć długoterminową i notatki z poprzednich rozmów (auta, usterki, ustalenia).',
     'parameters': {'type': 'OBJECT', 'properties': {'zapytanie': {'type': 'STRING'}}, 'required': ['zapytanie']}},
    {'name': 'znajdz_zlecenie', 'level': READ,
     'description': 'Szuka otwartych zleceń w AutoLogice po numerze rejestracyjnym, marce, modelu, kliencie albo opisie.',
     'parameters': {'type': 'OBJECT', 'properties': {'fraza': {'type': 'STRING'}}, 'required': ['fraza']}},
    {'name': 'szczegoly_zlecenia', 'level': READ,
     'description': 'Szczegóły jednego zlecenia z AutoLogiki: status, notatki, diagnostyka, części, płatności.',
     'parameters': {'type': 'OBJECT', 'properties': {'id': {'type': 'INTEGER', 'description': 'Numer zlecenia z znajdz_zlecenie. Pomiń, gdy chodzi o aktualne zlecenie („to auto”).'}}}},
    {'name': 'aktualne_zlecenie', 'level': CONVERSATION,
     'description': 'Zlecenie, o którym właśnie rozmawiacie („to auto”, „to zlecenie”): sprawdzenie, ustawienie („pracuję teraz przy…”) albo wyczyszczenie („skończyłem z tym autem”). Nie zmienia niczego w AutoLogice.',
     'parameters': {'type': 'OBJECT', 'properties': {'akcja': {'type': 'STRING', 'enum': ['pokaz', 'ustaw', 'wyczysc']},
                                                     'id': {'type': 'INTEGER', 'description': 'Numer zlecenia, tylko dla akcji ustaw'}}, 'required': ['akcja']}},
    {'name': 'dodaj_zadanie', 'level': NOTE, 'about': 'zadania', 'silentable': True,
     'description': 'Dodaje zadanie albo przypomnienie do listy zadań właściciela.',
     'parameters': {'type': 'OBJECT', 'properties': {'tresc': {'type': 'STRING'},
                                                     'termin': {'type': 'STRING', 'description': 'Opcjonalnie RRRR-MM-DD'}},
                    'required': ['tresc']}},
    {'name': 'lista_zadan', 'level': READ,
     'description': 'Otwarte zadania właściciela.'},
    {'name': 'zakoncz_zadanie', 'level': NOTE, 'about': 'zadania', 'silentable': True,
     'description': 'Oznacza zadanie jako wykonane. Podaj numer z lista_zadan albo kilka słów z treści.',
     'parameters': {'type': 'OBJECT', 'properties': {'nr': {'type': 'INTEGER'}, 'opis': {'type': 'STRING'}}}},
    {'name': 'stan_systemu', 'level': READ,
     'description': 'Stan usług JARVIS-a: brama, AutoLogika, kamery, ogrzewanie, wyszukiwanie w internecie, pamięć.'},
    {'name': 'ogrzewanie', 'level': PHYSICAL, 'free': ('stan',), 'silentable': True,
     'description': 'Ogrzewanie warsztatu (palnik): stan i temperatura w warsztacie, ustawienie zadanej temperatury albo wyłączenie. '
                    'Awarii palnika nie da się skasować zdalnie — tylko na panelu palnika.',
     'parameters': {'type': 'OBJECT', 'properties': {
         'akcja': {'type': 'STRING', 'enum': ['stan', 'ustaw', 'wylacz']},
         'temperatura': {'type': 'NUMBER', 'description': 'Zadana temperatura warsztatu w °C (5–28), dla akcji ustaw'},
         'czas_dojscia_min': {'type': 'INTEGER', 'description': 'Opcjonalnie: w ile minut dojść do temperatury'}},
         'required': ['akcja']}},
    {'name': 'naucz_sie', 'level': NOTE, 'about': 'zasady',
     'description': 'Zapisuje zasadę zachowania podaną przez właściciela („od teraz…”, „zawsze…”). Obowiązuje od razu i w kolejnych rozmowach.',
     'parameters': {'type': 'OBJECT', 'properties': {'zasada': {'type': 'STRING', 'description': 'Jedno zdanie w trybie polecenia dla JARVIS-a'}},
                    'required': ['zasada']}},
    {'name': 'zapomnij_zasade', 'level': NOTE, 'about': 'zasady',
     'description': 'Usuwa nauczoną zasadę. Podaj kilka słów z jej treści.',
     'parameters': {'type': 'OBJECT', 'properties': {'opis': {'type': 'STRING'}}, 'required': ['opis']}},
    {'name': 'tryb_cichy', 'level': CONVERSATION, 'siri': False,
     'description': 'Włącza albo wyłącza wykonywanie czynności po cichu (bez odpowiedzi głosem, tylko krótki dźwięk).',
     'parameters': {'type': 'OBJECT', 'properties': {'czynnosc': {'type': 'STRING', 'enum': []},
                                                     'cicho': {'type': 'BOOLEAN'}}, 'required': ['czynnosc', 'cicho']}},
    {'name': 'koniec_rozmowy', 'level': CONVERSATION, 'siri': False,
     'description': 'Kończy rozmowę (w trybie czuwania JARVIS wraca do czekania na „Jarvis”).'},
)
BY_NAME = {tool['name']: tool for tool in CATALOG}
SILENTABLE = tuple(tool['name'] for tool in CATALOG if tool.get('silentable'))
BY_NAME['tryb_cichy']['parameters']['properties']['czynnosc']['enum'] = list(SILENTABLE)


def _validate(catalog):
    """A mistake in the catalog stops the program at start instead of weakening a rule."""
    if len(BY_NAME) != len(catalog):
        raise ValueError('Duplicate tool name')
    for tool in catalog:
        name, parameters = tool['name'], tool.get('parameters', {'type': 'OBJECT', 'properties': {}})
        properties = parameters['properties']
        actions = properties.get('akcja', {}).get('enum', [])
        if (set(tool) - _FIELDS or tool.get('level') not in (READ, CONVERSATION, NOTE, PHYSICAL) or not tool['description']
                or set(parameters) - {'type', 'properties', 'required'} or set(parameters.get('required', [])) - set(properties)
                or any(set(p) - {'type', 'enum', 'description'} or p.get('type') not in _TYPES for p in properties.values())
                or set(tool.get('free', ())) - set(actions) or tool.get('confirm') not in (None, SPOKEN)):
            raise ValueError('Invalid tool description: ' + name)
        if tool['level'] in (READ, CONVERSATION) and (tool.get('silentable') or tool.get('confirm')):
            raise ValueError('Only a change can be silent or confirmed: ' + name)
        if tool.get('about') and tool['level'] != NOTE:
            raise ValueError('Only notes share a subject: ' + name)
        if tool.get('confirm') and ('potwierdzone' not in properties or tool.get('siri', True)):
            raise ValueError('Spoken confirmation needs a live conversation: ' + name)


_validate(CATALOG)


def declarations(siri=False):
    """What the model is shown. Results are needed before JARVIS speaks (no "already opened" before the gate
    answered), so live calls are synchronous; ``behavior`` exists only in the Live API."""
    return [{'functionDeclarations': [
        {**{k: tool[k] for k in ('name', 'description', 'parameters') if k in tool}, **({} if siri else {'behavior': 'BLOCKING'})}
        for tool in CATALOG if not siri or tool.get('siri', True)]}]


def changes(name, args):
    """True when the call writes or moves something, so it must not be repeated after an interruption."""
    tool = BY_NAME.get(name)
    action = args.get('akcja') if isinstance(args, dict) else None
    return tool is not None and tool['level'] in (NOTE, PHYSICAL) and not (isinstance(action, str) and action in tool.get('free', ()))


def same_thing(one, other):
    """Two changing tools whose effects can undo each other."""
    one, other = BY_NAME.get(one), BY_NAME.get(other)
    return bool(one and other) and one.get('about', one['name']) == other.get('about', other['name'])


def is_device(name):
    return name in BY_NAME and BY_NAME[name]['level'] == PHYSICAL


def _fits(value, kind):
    if kind == 'STRING':
        return isinstance(value, str) and len(value) <= MAX_TEXT
    if kind == 'BOOLEAN':
        return isinstance(value, bool)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return type(value) is int if kind == 'INTEGER' else math.isfinite(value)


def checked_args(name, args):
    """(arguments, None) or (None, reason told to the model). A changing call with an argument nobody knows is refused, not
    done in part ("wyłącz grzanie w biurze"); a lookup only ignores it. Null means not given, 5.0 means 5."""
    tool = BY_NAME.get(name)
    if tool is None:
        return None, 'Nieznane narzędzie'
    if args is not None and not isinstance(args, dict):
        return None, 'Nieprawidłowe argumenty'
    parameters = tool.get('parameters', {})
    properties, out = parameters.get('properties', {}), {}
    given = {key: value for key, value in (args or {}).items() if value is not None}
    action = given.get('akcja')
    safe = isinstance(action, str) and action in tool.get('free', ())  # nothing may stand in the way of stopping the gate
    for key, value in given.items():
        rule = properties.get(key)
        if rule is None:
            if changes(name, given):
                return None, 'Nieznany argument: ' + str(key)[:40]
            continue
        if rule['type'] == 'INTEGER' and isinstance(value, float) and value.is_integer():
            value = int(value)
        if not _fits(value, rule['type']) or ('enum' in rule and value not in rule['enum']):
            if safe and key != 'akcja':
                continue
            return None, 'Nieprawidłowa wartość: ' + key + ('. Możliwe: ' + ', '.join(rule['enum']) if 'enum' in rule else '')
        out[key] = value
    missing = [key for key in parameters.get('required', []) if key not in out]
    return (None, 'Brakuje: ' + ', '.join(missing)) if missing else (out, None)
