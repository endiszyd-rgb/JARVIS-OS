"""CL-301: the model cannot confirm a gate movement by itself, and a real stop signal is never delayed."""
import asyncio
import contextlib
import json
import sqlite3

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from jarvis import gate, live_voice
from jarvis.main import create_app
from tests.test_live_interruption import Provider

class _Rows:
    def execute(self, *args):
        return self


sqlite3_stub = _Rows()
OPEN = {'akcja': 'uruchom'}
YES = {'akcja': 'uruchom', 'potwierdzone': True}


def confirmed(*between, late=(), confirm=YES):
    """Runs: command → question → ``between`` → model says potwierdzone=true. True when that flag reached the gate."""
    async def scenario():
        provider, seen = Provider(), []

        async def tool(args):
            seen.append(args)
            return {'wykonano': 'toggle'} if args.get('potwierdzone') else {'wymaga_potwierdzenia': 'Uruchomić bramę?'}

        async def ignore(kind, payload):
            pass

        session = live_voice.Session(provider, {'brama': tool}, ignore, 60)
        provider.send_text = lambda text: asyncio.sleep(0)
        pump = asyncio.create_task(session.pump_provider())
        for event in (('user_text', 'uruchom bramę'), ('tool_call', 'a', 'brama', OPEN)):
            await provider.queue.put(event)
        await asyncio.sleep(0.02)
        for event in between:
            if event[0] == 'typed':
                await session.from_client_text(event[1])
            else:
                await provider.queue.put(event)
        await provider.queue.put(('tool_call', 'b', 'brama', confirm))
        await asyncio.sleep(0.02)
        for event in late:
            await provider.queue.put(event)
        while len(seen) < 2:
            await asyncio.sleep(0.01)
        await provider.queue.put(None)
        await pump
        return seen[1].get('potwierdzone') is True
    return asyncio.run(scenario())


END = ('turn_complete',)


@pytest.mark.parametrize('between', [
    [END, ('user_text', 'tak')],
    [END, ('user_text', 'Tak,'), ('user_text', ' dawaj')],
    [('interrupted',), ('user_text', 'Tak.')],          # answered before the question was finished
    [END, ('user_text', 'ta'), ('user_text', 'k')],
    [END, ('user_text', 'nie'), END, ('user_text', 'tak')],  # changed his mind in the next sentence
    [('typed', 'tak')]])
def test_the_owners_answer_confirms(between):
    assert confirmed(*between) is True


@pytest.mark.parametrize('between', [
    [],                                                 # the model answers its own question
    [END],                                              # nobody answered
    [END, ('jarvis_text', 'Tak.'), END],                # only JARVIS spoke
    [END, ('user_text', 'yyy')],                        # noise or unclear speech
    [END, ('user_text', 'nie'), ('user_text', ' tak')], # "nie tak" in one sentence
    [END, ('user_text', 'tak'), END, ('user_text', 'czekaj')],
    [('jarvis_text', 'Uruchomić bramę?'), ('user_text', 'Tak, uruchom bramę'), END],  # late transcript, said before the question
    [('jarvis_text', 'Uruchomić bramę?'), ('user_text', 'uruchom bramę')],  # late transcript of the command itself
    [END, ('user_text', 'nie')],
    [END, ('user_text', 'n'), ('user_text', 'ie')],
    [END, ('user_text', 'uruchom bramę'), ('user_text', 'nie trzeba')],
    [END, ('user_text', 'tak'), ('user_text', 'stop')],
    [('typed', 'nie')]])
def test_the_model_alone_or_a_refusal_does_not_confirm(between):
    assert confirmed(*between) is False


def test_a_transcript_just_after_the_models_call_is_waited_for():
    assert confirmed(END, late=[('user_text', 'tak')]) is True
    assert confirmed(END, late=[('user_text', 'nie')]) is False


def said(text, **more):
    return list(live_voice.GeminiLive.translate({'serverContent': {'inputTranscription': {'text': text}, **more}}))


def test_an_answer_that_cuts_the_question_in_counts_when_gemini_sends_both_in_one_message():
    old = {'outputTranscription': {'text': 'Uruchomić bra'}}
    assert said('Tak.', interrupted=True, **old) == [('jarvis_text', 'Uruchomić bra'), ('interrupted',), ('user_text', 'Tak.')]
    assert confirmed(*said('Tak.', interrupted=True, **old)) is True
    assert confirmed(*said('Tak.', interrupted=True, turnComplete=True)) is True
    assert confirmed(*said('Nie.', interrupted=True)) is False
    assert confirmed(*said('Tak.')) is False   # no interruption: these words may come from before the question


def test_yes_to_one_movement_does_not_confirm_another():
    assert confirmed(END, ('user_text', 'tak'), confirm={'akcja': 'zamknij', 'potwierdzone': True}) is False


def test_one_yes_is_used_once():
    async def scenario():
        provider, seen = Provider(), []

        async def tool(args):
            seen.append(args.get('potwierdzone') is True)
            return {'wykonano': 'toggle'} if seen[-1] else {'wymaga_potwierdzenia': 'Uruchomić bramę?'}

        async def ignore(kind, payload):
            pass

        pump = asyncio.create_task(live_voice.Session(provider, {'brama': tool}, ignore, 60).pump_provider())
        for event in (('tool_call', 'a', 'brama', OPEN), END, ('user_text', 'tak'), ('tool_call', 'b', 'brama', YES), ('tool_call', 'c', 'brama', YES), END,
                      ('tool_call', 'd', 'brama', YES)):
            await provider.queue.put(event)
            await asyncio.sleep(0 if event[1:2] == ('b',) else 0.02)
        await asyncio.sleep(0.3)
        await provider.queue.put(None)
        await pump
        return seen
    assert asyncio.run(scenario()) == [False, True, False, False]


@pytest.fixture(autouse=True)
def short_wait(monkeypatch):
    monkeypatch.setattr(live_voice, 'TRANSCRIPT_WAIT_SECONDS', 0.2)


def test_confirmation_sent_together_with_the_command_does_not_count():
    async def scenario():
        provider, seen = Provider(), []

        async def tool(args):
            seen.append(args)
            return {'wymaga_potwierdzenia': 'Uruchomić bramę?'}

        async def ignore(kind, payload):
            pass

        session = live_voice.Session(provider, {'brama': tool}, ignore, 60)
        for event in (END, ('tool_call', 'a', 'brama', OPEN), ('tool_call', 'b', 'brama', YES), None):
            await provider.queue.put(event)
        await session.pump_provider()
        await asyncio.sleep(0.02)
        return seen
    assert asyncio.run(scenario()) == [OPEN, OPEN]


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / 'gate.db', 'k' * 40), base_url='http://127.0.0.1:17321', headers={'X-Jarvis-Key': 'k' * 40}) as c:
        yield c


def configure(client, **config):
    revision = client.get('/api/v1/devices/gate/config').json()['revision']
    response = client.put('/api/v1/devices/gate/config', json={'revision': revision, 'config': config})
    assert response.status_code == 200, response.text


def command(client, action, **body):
    return client.post('/api/v1/devices/gate/command', json={'action': action, **body})


def test_separate_stop_works_at_once_and_cancels_a_waiting_question(client):
    configure(client, driver='simulator', require_confirmation=True, cooldown_seconds=60)
    first = command(client, 'open').json()
    assert command(client, 'open', confirm_token=first['confirm_token']).json()['gate']['state'] == 'opening'
    waiting = command(client, 'close').json()
    stopped = command(client, 'stop')
    assert stopped.status_code == 200 and stopped.json()['status'] == 'executed' and stopped.json()['gate']['state'] == 'stopped'
    assert command(client, 'close', confirm_token=waiting['confirm_token']).json()['status'] == 'confirmation_required'
    assert command(client, 'stop').json()['status'] == 'executed'  # repeating it is harmless


def test_movement_still_needs_the_cooldown_after_a_stop(client):
    configure(client, driver='simulator', cooldown_seconds=60)
    assert command(client, 'stop').status_code == 200 and command(client, 'open').status_code == 429


HTTP = {'open_url': 'http://10.0.0.2/open'}
TUYA = {'client_id': 'abcdefgh12345678', 'client_secret': 'x' * 32, 'device_id': 'device1234567890'}
LOCAL = {'address': '192.168.1.50', 'device_id': 'device1234567890', 'local_key': 'k' * 16}


@pytest.mark.parametrize('config,separate', [
    ({'driver': 'http', 'http': HTTP}, False),
    ({'driver': 'http', 'http': {**HTTP, 'stop_url': 'http://10.0.0.2/open'}}, False),
    ({'driver': 'http', 'http': {**HTTP, 'stop_url': 'http://10.0.0.2/stop'}}, True),
    ({'driver': 'tuya_local', 'tuya_local': LOCAL}, False),
    ({'driver': 'tuya_local', 'tuya_local': {**LOCAL, 'stop_dp': 1}}, False),
    ({'driver': 'tuya_local', 'pulse': True, 'tuya_local': {**LOCAL, 'stop_dp': 1, 'stop_value': 'stop'}}, False),
    ({'driver': 'tuya_local', 'tuya_local': {**LOCAL, 'stop_dp': 1, 'stop_value': 'stop'}}, True),
    ({'driver': 'tuya_local', 'pulse': True, 'tuya_local': {**LOCAL, 'stop_dp': 2}}, True),
    ({'driver': 'disabled'}, False)])
def test_only_a_verified_stop_that_cannot_start_the_gate_is_urgent(config, separate):
    assert gate.separate_stop(gate.GateConfig(**config, stop_verified=True)) is separate
    assert gate.separate_stop(gate.GateConfig(**config)) is False  # different addresses alone prove nothing


def test_urgent_stop_waits_only_for_the_command_being_sent():
    config = gate.GateConfig(driver='tuya_local', stop_verified=True, cooldown_seconds=60, tuya_local={**LOCAL, 'stop_dp': 2})
    controller, order = gate.Controller(), []

    class Slow:
        live = False

        async def command(self, action, state):
            order.append(action + ' start')
            await asyncio.sleep(0.05 if action == 'open' else 0)
            order.append(action + ' end')
            return {'state': 'opening' if action == 'open' else 'stopped', 'external_request_sent': False}

    controller._driver_cache = (1, Slow())

    async def scenario():
        def run(action):
            return controller.execute(config, 1, action, source='voice', actor='a', c_factory=lambda: contextlib.nullcontext(sqlite3_stub), audit=lambda *a: None)
        moving = asyncio.create_task(run('open'))
        await asyncio.sleep(0.01)
        result = await run('stop')
        await moving
        return result
    assert asyncio.run(scenario())['gate']['state'] == 'stopped'
    assert order == ['open start', 'open end', 'stop start', 'stop end']  # never overtakes the movement it must stop


def test_stop_on_the_same_button_keeps_confirmation_and_cooldown(monkeypatch):
    config = gate.GateConfig(driver='tuya_local', pulse=True, require_confirmation=True, tuya_local={**LOCAL, 'stop_dp': 1})
    controller, sent = gate.Controller(), []

    class Driver:
        live = False

        async def command(self, action, state):
            sent.append(action)

    controller._driver_cache = (1, Driver())
    result = asyncio.run(controller.execute(config, 1, 'stop', source='voice', actor='a', c_factory=None, audit=None))
    assert result['status'] == 'confirmation_required' and sent == []
    controller.last_command = __import__('time').time()
    config.require_confirmation = False
    with pytest.raises(HTTPException) as caught:
        asyncio.run(controller.execute(config, 1, 'stop', source='voice', actor='a', c_factory=None, audit=None))
    assert caught.value.status_code == 429 and sent == []


# --------------------------------------------------------------------------- one button: the same press starts and stops

class Button:
    """A gate with one button, driven by a clock of its own."""

    def __init__(self, monkeypatch, travel=20, **config):
        self.now, self.sent, self.fail = 1000.0, [], False
        monkeypatch.setattr(gate.time, 'time', lambda: self.now)
        self.config = gate.GateConfig(driver='tuya_local', pulse=True, travel_seconds=travel, tuya_local=LOCAL, **config)
        self.controller = gate.Controller()
        self.controller._driver_cache = (1, self)
        self.revision = 1

    live = False

    async def command(self, action, state):
        self.sent.append(action)
        if self.fail:
            raise TimeoutError
        return {'state': 'opening', 'external_request_sent': False}

    def run(self, action, after=0.0, **extra):
        self.now += after
        return asyncio.run(self.controller.execute(self.config, self.revision, action, source='voice', actor='a', c_factory=lambda: contextlib.nullcontext(sqlite3_stub), audit=lambda *a: None, **extra))

    def from_the_end(self):
        """One whole run, so the gate is known to stand at an end of its travel."""
        confirmed = {'confirm_token': self.run('toggle')['confirm_token']} if self.config.require_confirmation else {}
        self.run('toggle', **confirmed)
        self.now += 100
        self.sent.clear()
        return self

    def refused(self, after=0.0):
        count = len(self.sent)
        with pytest.raises(HTTPException) as caught:
            self.run('stop', after)
        assert caught.value.status_code == 409 and len(self.sent) == count and 'Nie wiem' in caught.value.detail


def test_stop_presses_the_button_of_a_moving_gate_without_question_or_cooldown(monkeypatch):
    button = Button(monkeypatch, require_confirmation=True, cooldown_seconds=60).from_the_end()
    token = button.run('toggle')['confirm_token']
    button.run('toggle', confirm_token=token)
    result = button.run('stop', 3)
    assert result['status'] == 'executed' and result['gate']['state'] == 'stopped' and button.sent == ['open', 'open']
    button.refused(1)  # a second "stop" would start it again


def test_stop_never_starts_a_gate_that_may_be_standing(monkeypatch):
    button = Button(monkeypatch, cooldown_seconds=0)
    button.refused()                    # nothing known after a start of JARVIS
    button.run('toggle')
    button.refused(2)                   # it might have stood just before the end, and stopped already
    button.run('toggle', 60)
    button.refused(16)                  # close to the end of travel (20 s) it may already stand
    button.run('toggle', 60)
    button.run('toggle', 3)             # the owner stopped it with "brama"
    button.refused(1)
    button.run('toggle', 60)            # started half way: the run is shorter than usual
    button.refused(3)
    button.run('toggle', 60)            # from the end of travel again
    assert button.run('stop', 3)['gate']['state'] == 'stopped'


def test_unanswered_signal_is_not_repeated_by_stop(monkeypatch):
    button = Button(monkeypatch, cooldown_seconds=0).from_the_end()
    button.run('toggle')
    button.fail = True
    with pytest.raises(HTTPException):
        button.run('stop', 2)
    button.fail = False
    button.refused(1)
    button.run('toggle', 60)            # where it stands is unknown again
    button.refused(2)


def test_another_gate_in_the_settings_is_never_stopped_with_the_old_one(monkeypatch):
    button = Button(monkeypatch, require_confirmation=True, cooldown_seconds=0).from_the_end()
    button.run('toggle', confirm_token=button.run('toggle')['confirm_token'])
    button.revision = 2                 # saved while the first gate is moving
    button.controller._driver_cache = (2, button)
    button.refused(2)
    button.run('toggle', confirm_token=button.run('toggle')['confirm_token'])
    button.refused(2)                   # nothing is known about the new one either
    button.now += 60
    button.run('toggle', confirm_token=button.run('toggle')['confirm_token'])
    assert button.run('stop', 2)['gate']['state'] == 'stopped'


def test_a_configured_but_unchecked_stop_signal_is_not_replaced_by_the_button(monkeypatch):
    button = Button(monkeypatch, cooldown_seconds=0)
    button.config = button.config.model_copy(update={'tuya_local': gate.TuyaLocalDriver(**LOCAL, stop_dp=2)})
    button.run('stop')
    assert button.sent == ['stop']


def test_a_look_nobody_asked_for_does_not_take_away_the_stop(monkeypatch):
    """CL-504 looks at the gate every few minutes; it must neither read nor touch a one-button gate that may still move."""
    button, reads = Button(monkeypatch, cooldown_seconds=0).from_the_end(), []

    async def status(state):
        reads.append(1)
        return {'state': 'closed', 'measured': True, 'external_request_sent': False}

    button.status = status
    look = lambda: asyncio.run(button.controller.observe(button.config, button.revision))  # noqa: E731
    button.run('toggle')
    button.now += 2
    assert look() == 'unknown' and reads == []
    assert button.run('stop', 1)['gate']['state'] == 'stopped'
    button.now += 60
    assert look() == 'closed' and reads == [1]


@pytest.mark.parametrize('seen', ['closed', 'open'])
def test_a_position_sensor_does_not_hide_a_movement(monkeypatch, seen):
    """A sensor of one end says "closed" all the way, so reading it must not make a moving gate look like a standing one."""
    button = Button(monkeypatch, cooldown_seconds=0).from_the_end()

    async def status(state):
        return {'state': seen, 'external_request_sent': False}

    button.status = status
    button.run('toggle')
    button.run('status', 2)
    button.refused(1)                   # the sensor made it uncertain
    button.run('toggle', 1)             # this press stopped it
    button.refused(1)
    button.run('toggle', 60)            # from half way
    button.refused(1)


def saved_config(client):
    return client.get('/api/v1/devices/gate/config').json()['config']


@pytest.mark.parametrize('change', [
    {'tuya_local': {'address': '192.168.1.51'}}, {'tuya_local': {'device_id': 'other12345678901'}}, {'tuya_local': {'stop_dp': 3}}, {'tuya_local': {'stop_value': False}},
    {'tuya_local': {'open_dp': 4}}, {'pulse': True}, {'driver': 'http', 'http': {**HTTP, 'stop_url': 'http://10.0.0.2/stop'}}])
def test_another_device_or_signal_must_be_checked_again(client, change):
    config = {'driver': 'tuya_local', 'stop_verified': True, 'tuya_local': {**LOCAL, 'stop_dp': 2}}
    configure(client, **config)
    assert saved_config(client)['stop_verified'] is True  # ticked in the same save as the first setup
    changed = {**config, **{k: {**config.get(k, {}), **v} if isinstance(v, dict) else v for k, v in change.items()}}
    configure(client, **changed)
    assert saved_config(client)['stop_verified'] is False
    configure(client, **changed)  # the owner checked it and ticked the box again
    assert saved_config(client)['stop_verified'] is True


def test_settings_that_do_not_touch_the_signals_keep_the_check(client):
    config = {'driver': 'tuya_local', 'stop_verified': True, 'tuya_local': {**LOCAL, 'stop_dp': 2}}
    configure(client, **config)
    configure(client, **{**config, 'name': 'Brama 1', 'travel_seconds': 20, 'tuya_local': {**config['tuya_local'], 'local_key': 'n' * 16}})
    assert saved_config(client)['stop_verified'] is True


def test_going_back_to_the_released_version_keeps_the_gate(client, tmp_path):
    """0.25.0 refuses settings with a field it does not know and would run the simulator instead of the gate."""
    configure(client, driver='tuya_local', stop_verified=True, tuya_local={**LOCAL, 'stop_dp': 2})
    with sqlite3.connect(tmp_path / 'gate.db') as db:
        stored = json.loads(db.execute("SELECT value FROM device_config WHERE id='gate'").fetchone()[0])
        assert set(stored) == {'driver', 'name', 'require_confirmation', 'cooldown_seconds', 'travel_seconds', 'pulse', *gate.SECTIONS.values()}
        stored['tuya_local']['stop_dp'] = 3   # changed there; back in this version the old check no longer counts
        db.execute("UPDATE device_config SET value=? WHERE id='gate'", (json.dumps(stored),))
    assert saved_config(client)['driver'] == 'tuya_local' and saved_config(client)['stop_verified'] is False
