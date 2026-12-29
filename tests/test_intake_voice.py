"""CL-104: taking in a car in a live conversation. The model talks and calls tools; only the owner's "tak" to the very
question that was read can save. AutoLogika is the contract mock."""
import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from jarvis import live_voice, tool_catalog
from jarvis.main import create_app
from tests.test_intake_flow import JAN, JEEP, OTHER, SAID, Talk, Workshop
from tests.test_live_voice import KEY, FakeProvider, enable

DATA = {'akcja': 'dane', **SAID}
SAVE = {'akcja': 'zapisz'}
END = ('turn_complete',)
YES = ('user_text', 'tak')


class Script(FakeProvider):
    """Sends the next batch of events after every tool answer."""

    def __init__(self, steps):
        super().__init__()
        self.steps, self.answers, self.calls = list(steps), [], 0

    async def send_text(self, text):
        if text == live_voice.GREETING:
            await self.go_on()

    async def send_tool_response(self, responses):
        self.answers += [row['response'] for row in responses]
        if len(self.answers) == self.calls:
            await self.go_on()

    async def go_on(self):
        batch = self.steps.pop(0) if self.steps else [None]
        if not self.steps and not any(isinstance(event, dict) for event in batch):
            batch = [event for event in batch if event is not None] + [None]
        for event in batch:
            if isinstance(event, dict):
                self.calls += 1
                event = ('tool_call', f'c{self.calls}', event.pop('tool', 'przyjecie_auta'), event)
            await self.queue.put(event)


@pytest.fixture(autouse=True)
def short_wait(monkeypatch):
    monkeypatch.setattr(live_voice, 'TRANSCRIPT_WAIT_SECONDS', 0.1)


def talk(tmp_path, *steps, server=None, paired=True):
    server = server or Workshop([JAN], [JEEP])
    script, talks = Script([[dict(e) if isinstance(e, dict) else e for e in step] for step in steps]), []
    app = create_app(tmp_path / 'voice.db', KEY)
    app.state.live_provider_factory = lambda config: script

    def factory(session_id):
        talks.append(Talk(server))
        return talks[-1].intake
    if paired:
        app.state.intake_factory = factory
    with TestClient(app, base_url='http://127.0.0.1:17321') as client:
        enable(client)
        with client.websocket_connect('/api/v1/voice/live') as ws:
            ws.send_json({'type': 'auth', 'token': KEY})
            while True:
                message = ws.receive()
                if message['type'] == 'websocket.close' or message.get('text') and json.loads(message['text'])['type'] in ('ended', 'error'):
                    break
    return server, script, talks[0] if talks else None


def test_a_car_is_taken_in_by_conversation(tmp_path):
    server, script, talk_ = talk(tmp_path, [('user_text', 'przyjmij jeepa Kowalskiego'), DATA], [('jarvis_text', 'Zapisać?'), END, YES, SAVE], [END])
    asked, saved = script.answers
    assert asked['wymaga_potwierdzenia'] is True and asked['pytanie'].endswith('Zapisać?') and '_pytanie' not in asked
    assert saved['zapisano_w_autologice'] is True and server.saved() == 1
    assert talk_.signed[0][2] == 'voice' and talk_.signed[0][1].startswith('turn_')
    assert script.optional_tools == ('przyjecie_auta',)


@pytest.mark.parametrize('between', [
    [SAVE],                                                    # the model answers itself at once
    [END, SAVE],                                               # nobody answered
    [END, ('jarvis_text', 'Tak.'), END, SAVE],
    [END, ('user_text', 'nie'), SAVE],
    [END, ('user_text', 'tak, ale poczekaj'), SAVE],
    [END, {**SAVE, 'potwierdzone': True}]])
def test_the_model_cannot_save_without_the_owner(tmp_path, between):
    server, script, talk_ = talk(tmp_path, [DATA], between, [END])
    assert server.saved() == 0 and talk_.signed == [] and not server.sent('/intake/commit')
    assert not any(answer.get('zapisano_w_autologice') for answer in script.answers)


def test_yes_to_the_old_question_does_not_save_corrected_data(tmp_path):
    """The model sends a correction together with "zapisz": the owner heard only the old content."""
    server, script, _ = talk(tmp_path, [DATA], [END, YES, {'akcja': 'dane', 'usterka': 'nie odpala'}, SAVE], [END])
    committed = [o['preview']['display']['complaint'] for o in server.operations.values() if o['state'] == 'COMMITTED']
    assert 'nie odpala' not in committed


def test_yes_to_the_gate_does_not_save_a_car_and_the_other_way(tmp_path):
    gate = {'tool': 'brama', 'akcja': 'uruchom'}

    async def scenario():
        seen, questions = [], iter(('op_1', None))

        async def intake(args):
            seen.append(('przyjecie_auta', args['akcja'], live_voice.approval.get()))
            return {'wymaga_potwierdzenia': True, 'pytanie': 'Zapisać?', '_pytanie': next(questions)}

        async def brama(args):
            seen.append(('brama', args['akcja'], args.get('potwierdzone')))
            return {'wymaga_potwierdzenia': 'Uruchomić bramę?'}

        async def ignore(kind, payload):
            pass
        script = Script([[dict(DATA)], [END, dict(gate)], [END, YES, dict(SAVE)], [END, YES, {**gate, 'potwierdzone': True}]])
        await script.connect(None, '')
        await script.go_on()
        await live_voice.Session(script, {'przyjecie_auta': intake, 'brama': brama}, ignore, 60).pump_provider()
        return seen
    seen = asyncio.run(scenario())
    assert seen[2] == ('przyjecie_auta', 'zapisz', None)       # that "tak" was about the gate
    assert seen[3] == ('brama', 'uruchom', None)               # and this one about the car


def test_one_yes_saves_one_car(tmp_path):
    second = {'akcja': 'dane', **OTHER}
    server, script, _ = talk(tmp_path, [DATA], [END, YES, SAVE], [second], [SAVE], [END])
    assert server.saved() == 1 and script.answers[2]['wymaga_potwierdzenia'] is True and script.answers[3]['wymaga_potwierdzenia'] is True


def test_a_repeated_save_tells_the_result_and_saves_nothing_more(tmp_path):
    server, script, _ = talk(tmp_path, [DATA], [END, YES, SAVE, ('interrupted',)], [SAVE], [END])
    assert server.saved() == 1 and script.answers[2]['zapisano_w_autologice'] is True and 'już zapisane' in script.answers[2]['uwaga']


def test_a_field_can_be_removed_and_the_intake_dropped(tmp_path):
    server, script, talk_ = talk(tmp_path, [{'akcja': 'dane', 'klient': 'Jan Kowalski', 'telefon': '600100200'}], [{'akcja': 'dane', 'usun': 'telefon'}],
                                 [{'akcja': 'odwolaj'}], [END])
    assert 'telefon' in script.answers[0]['dane'] and 'telefon' not in script.answers[1]['dane']
    assert script.answers[2]['etap'] == 'odwolane' and talk_.intake.draft.fields == {}


def test_a_summary_too_long_to_be_read_is_not_a_question():
    async def scenario():
        async def intake(args):
            return {'wymaga_potwierdzenia': True, 'pytanie': 'x' * 5000, '_pytanie': 'op'}

        async def ignore(kind, payload):
            pass
        script = Script([[dict(DATA)]])
        await script.connect(None, '')
        session = live_voice.Session(script, {'przyjecie_auta': intake}, ignore, 60)
        await script.go_on()
        await session.pump_provider()
        assert session.question is None and script.answers[0]['blad']
    asyncio.run(scenario())


def test_without_autologika_the_tool_does_not_exist(tmp_path):
    server, script, _ = talk(tmp_path, [DATA], [END], paired=False)
    assert script.answers == [{'blad': 'Nieznane narzędzie'}] and script.optional_tools == () and not server.requests
    assert 'przyjecie_auta' not in json.dumps(live_voice.TOOLS) and 'przyjecie_auta' not in json.dumps(tool_catalog.declarations(siri=True))


@pytest.mark.parametrize('extra, saved', [({'usterka': 'nie odpala'}, 0), ({'usun': 'marka'}, 0), ({'przebieg': 'dużo'}, 0), ({'wybor': '7'}, 0), ({'przebieg': 1000}, 0),
                                          ({'usterka': SAID['usterka'], 'rejestracja': 'PO1234A'}, 1)])
def test_data_bundled_with_save_is_read_first_unless_nothing_changed(tmp_path, extra, saved):
    server, script, talk_ = talk(tmp_path, [DATA], [END, YES, {**SAVE, **extra}], [END])
    assert server.saved() == saved and len(talk_.signed) == saved
    if 'usterka' in extra and not saved:
        assert script.answers[1]['wymaga_potwierdzenia'] is True and 'nie odpala' in script.answers[1]['pytanie']
