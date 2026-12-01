"""Full JARVIS through Siri / AirPods: a phone key with the assistant option gets the live tools, memory and tasks."""
import json
import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient

from jarvis import identity, text_agent
from jarvis.main import create_app
from tests.test_voice_ask import KEY, OWNER, TAILSCALE, account_with_2fa, anthropic_reply, configure

GOOGLE_KEY = 'AIza' + 'P' * 35


def gemini(*parts_list):
    """Scripted Gemini generateContent replies; records the request bodies."""
    queue = list(parts_list)

    def handler(request):
        handler.bodies.append(json.loads(request.content))
        handler.urls.append(str(request.url))
        reply = queue.pop(0)
        if isinstance(reply, int):
            return httpx.Response(reply, json={'error': {}})
        return httpx.Response(200, json={'candidates': [{'content': {'role': 'model', 'parts': reply}}]})
    handler.bodies, handler.urls = [], []
    return handler


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv('JARVIS_REMOTE_ACCESS', 'true')
    app = create_app(tmp_path / 'phone.db', KEY)
    app.state.web_answer_transport = httpx.MockTransport(lambda r: httpx.Response(200, json=anthropic_reply()))
    with TestClient(app, base_url='http://127.0.0.1:17321') as c:
        c.app_ref, c.path = app, tmp_path / 'phone.db'
        yield c


def enable_live(c):
    revision = c.get('/api/v1/config/live-voice', headers=OWNER).json()['revision']
    assert c.put('/api/v1/config/live-voice', headers=OWNER, json={'revision': revision, 'config': {'enabled': True, 'api_key': GOOGLE_KEY}}).status_code == 200


def ask(c, key, text):
    return c.post('/api/v1/voice/ask', headers={'X-Jarvis-Key': key, **TAILSCALE}, json={'text': text})


def test_assistant_key_uses_tools_memory_and_keeps_the_thread(client):
    enable_live(client)
    configure(client)
    auth = account_with_2fa(client)
    created = client.post('/api/v1/auth/device-keys', headers=auth, json={'name': 'AirPods iPhone', 'assistant': True}).json()
    assert created['assistant'] is True and 'assistant:use' in created['scopes']
    client.post('/api/v1/tasks', headers=OWNER, json={'text': 'Oddzwonić do Nowaka'})
    client.post('/api/v1/voice/rules', headers=OWNER, json={'text': 'Mów do mnie Endi.'})
    google = gemini(
        [{'functionCall': {'id': 'c1', 'name': 'dodaj_zadanie', 'args': {'tresc': 'Zamówić klocki do Jeepa', 'termin': '2026-12-04'}}, 'thoughtSignature': 'sig-1'}],
        [{'text': 'Zapisane, Endi: klocki do Jeepa na piątek.'}],
        [{'functionCall': {'name': 'lista_zadan', 'args': {}}}],
        [{'text': 'Masz dwa zadania: oddzwonić do Nowaka i zamówić klocki.'}])
    client.app_ref.state.text_agent_transport = httpx.MockTransport(google)
    first = ask(client, created['token'], 'zapisz żebym zamówił klocki do Jeepa na piątek').json()
    assert first == {'speech': 'Zapisane, Endi: klocki do Jeepa na piątek.', 'kind': 'assistant', 'sources': [], 'tools': ['dodaj_zadanie'],
                     'model': 'gemini-3.8-flash', 'ai_generated': True}
    second = ask(client, created['token'], 'co mam do zrobienia').json()
    assert second['speech'].startswith('Masz dwa zadania') and second['tools'] == ['lista_zadan']

    body = google.bodies[0]
    assert google.urls[0].endswith('/models/gemini-3.8-flash:generateContent') and GOOGLE_KEY not in google.urls[0]
    names = [f['name'] for f in body['tools'][0]['functionDeclarations']]
    assert 'dodaj_zadanie' in names and 'znajdz_zlecenie' in names and not {'brama', 'tryb_cichy', 'koniec_rozmowy'} & set(names)
    assert all('behavior' not in f for f in body['tools'][0]['functionDeclarations'])
    system = body['systemInstruction']['parts'][0]['text']
    assert 'przez Siri w słuchawkach' in system and 'Mów do mnie Endi.' in system and 'Oddzwonić do Nowaka' in system
    follow = google.bodies[1]['contents']
    assert follow[-2]['parts'][0]['thoughtSignature'] == 'sig-1'  # the model turn goes back unchanged
    assert follow[-1]['parts'][0]['functionResponse'] == {'name': 'dodaj_zadanie', 'id': 'c1',
                                                          'response': {'dodano': 'Zamówić klocki do Jeepa', 'termin': '2026-12-04'}}
    thread = google.bodies[2]['contents']
    assert thread[0]['parts'][0]['text'] == 'zapisz żebym zamówił klocki do Jeepa na piątek' and thread[1]['role'] == 'model'

    tasks = [t['text'] for t in client.get('/api/v1/tasks', headers=OWNER).json()['tasks']]
    assert sorted(tasks) == ['Oddzwonić do Nowaka', 'Zamówić klocki do Jeepa']
    calls = client.get('/api/v1/voice/calls', headers=OWNER).json()
    assert calls['total'] == 1 and calls['calls'][0]['channel'] == 'siri'  # one thread, two questions
    detail = client.get('/api/v1/voice/calls/' + calls['calls'][0]['id'], headers=OWNER).json()
    assert [role for role, _ in detail['transcript']] == ['user', 'jarvis', 'user', 'jarvis'] and detail['summary_source'] == 'auto'


def test_gate_stays_deterministic_and_plain_keys_keep_the_old_answers(client):
    enable_live(client)
    configure(client)
    auth = account_with_2fa(client)
    plain = client.post('/api/v1/auth/device-keys', headers=auth, json={'name': 'Stary iPhone'}).json()
    assert plain['assistant'] is False and 'assistant:use' not in plain['scopes']
    google = gemini()
    client.app_ref.state.text_agent_transport = httpx.MockTransport(google)
    old = ask(client, plain['token'], 'moment dokręcania kół Golf 7').json()
    assert old['kind'] == 'answer' and google.bodies == []  # internet answer as in 0.19.0, Gemini not used
    assert ask(client, plain['token'], 'brama').json()['kind'] == 'command'

    listed = client.get('/api/v1/auth/device-keys', headers=auth).json()['keys']
    assert [k['assistant'] for k in listed] == [False]
    assert client.patch('/api/v1/auth/device-keys/' + plain['id'], headers=auth, json={'assistant': True}).json() == {'id': plain['id'], 'assistant': True}
    client.app_ref.state.text_agent_transport = httpx.MockTransport(gemini([{'text': 'Jest 14:30.'}]))
    assert ask(client, plain['token'], 'która godzina').json()['kind'] == 'assistant'
    assert ask(client, plain['token'], 'brama').json()['kind'] == 'command'  # never through the model


def test_assistant_errors_are_spoken_and_without_a_google_key_it_falls_back(client):
    configure(client)
    auth = account_with_2fa(client)
    key = client.post('/api/v1/auth/device-keys', headers=auth, json={'name': 'iPhone', 'assistant': True}).json()['token']
    assert ask(client, key, 'moment dokręcania kół Golf 7').json()['kind'] == 'answer'  # no live key → internet answer
    enable_live(client)
    client.app_ref.state.text_agent_transport = httpx.MockTransport(gemini(429))
    failed = ask(client, key, 'co mam do zrobienia').json()
    assert failed['kind'] == 'error' and failed['speech'] == 'Nie mogę teraz odpowiedzieć: Wyczerpany limit Google.' and GOOGLE_KEY not in json.dumps(failed)


def test_only_owner_accounts_can_give_the_full_assistant(client):
    auth = account_with_2fa(client, username='mechanik', role='operator')
    refused = client.post('/api/v1/auth/device-keys', headers=auth, json={'name': 'Telefon', 'assistant': True})
    assert refused.status_code == 403
    plain = client.post('/api/v1/auth/device-keys', headers=auth, json={'name': 'Telefon'}).json()
    assert client.patch('/api/v1/auth/device-keys/' + plain['id'], headers=auth, json={'assistant': True}).status_code == 403


def test_the_agent_stops_after_too_many_rounds():
    import asyncio
    loop_reply = [{'functionCall': {'name': 'czas', 'args': {}}}]

    async def run_tool(name, args):
        return True, {'czas': '14:30'}
    with pytest.raises(Exception) as error:
        asyncio.run(text_agent.ask(api_key=GOOGLE_KEY, model='gemini-3.8-flash', system='S', history=[], text='?', tools_schema=__import__('jarvis.live_voice').live_voice.TOOLS,
                                   run_tool=run_tool, transport=httpx.MockTransport(gemini(*[loop_reply] * 6))))
    assert 'Za dużo kroków' in str(error.value.detail)


def test_schema_18_adds_the_assistant_flag_to_existing_phone_keys(tmp_path):
    path = tmp_path / 'old.db'
    with TestClient(create_app(path, KEY)):
        pass
    with sqlite3.connect(path) as db:
        db.execute('ALTER TABLE identity_device_keys DROP COLUMN assistant')
        db.execute('PRAGMA user_version=17')
    with TestClient(create_app(path, KEY)) as c:
        assert c.get('/health').status_code == 200
    with sqlite3.connect(path) as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == 19
        assert 'assistant' in [row[1] for row in db.execute('PRAGMA table_info(identity_device_keys)')]
    assert len(list((tmp_path / 'backups').glob('before-schema19-*.sqlite3'))) == 1
    assert identity.ASSISTANT_SCOPE == 'assistant:use'
