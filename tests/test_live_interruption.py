"""An interrupted command is not executed twice when gemini-3.8-live drops its result and repeats the call.

Reported by users of the API (discuss.ai.google.dev 186229 and 196216); reproduced here with a scripted provider only.
"""
import asyncio

import pytest

from jarvis import live_voice


class Provider(live_voice.LiveProvider):
    def __init__(self):
        self.queue = asyncio.Queue()
        self.sent = []

    async def send_tool_response(self, responses):
        self.sent += [(r['id'], r['response']) for r in responses]

    async def events(self):
        while (event := await self.queue.get()) is not None:
            yield event


def run(script, handler, name='brama'):
    """script(provider, gate): gate opens the running handler. Returns (executions, responses by call id)."""
    async def scenario():
        provider, release, calls = Provider(), asyncio.Event(), []

        async def tool(args):
            calls.append(args)
            await release.wait()
            return handler(args)

        async def ignore(kind, payload):
            pass

        session = live_voice.Session(provider, {name: tool}, ignore, 60)
        pump = asyncio.create_task(session.pump_provider())

        async def put(*events):
            for event in events:
                await provider.queue.put(event)
            await asyncio.sleep(0.02)

        await script(put, release, session)
        await asyncio.sleep(0.02)
        await provider.queue.put(None)
        await pump
        return calls, dict(provider.sent)
    return asyncio.run(scenario())


OPEN = {'akcja': 'uruchom'}
DONE = lambda args: {'wykonano': 'toggle'}  # noqa: E731


@pytest.mark.parametrize('signal', [('interrupted',), ('tool_cancelled', ['a'])])
@pytest.mark.parametrize('finished_first', [True, False])
def test_repeat_after_an_interruption_gets_the_first_result(signal, finished_first):
    async def script(put, release, session):
        await put(('tool_call', 'a', 'brama', OPEN), signal)
        if finished_first:
            release.set()
        await put(('tool_call', 'b', 'brama', {**OPEN, 'potwierdzone': True}))
        release.set()
        await put()
        await put(('tool_call', 'c', 'brama', OPEN))  # the owner really wants it again

    calls, sent = run(script, DONE)
    assert len(calls) == 2 and sent['a'] == {'wykonano': 'toggle'} == sent['c']
    assert sent['b']['wykonano'] == 'toggle' and 'Nie wykonano go drugi raz' in sent['b']['juz_wykonano']


def test_interruption_just_after_the_command_counts_but_a_later_one_does_not(monkeypatch):
    def scenario(wait):
        async def script(put, release, session):
            release.set()
            await put(('tool_call', 'a', 'brama', OPEN))
            session.actions['a']['ended'] -= wait
            await put(('interrupted',), ('tool_call', 'b', 'brama', OPEN))
        return len(run(script, DONE)[0])
    assert scenario(1) == 1 and scenario(3) == 2


def test_the_repeat_can_be_interrupted_too():
    async def script(put, release, session):
        release.set()
        for call_id in 'abc':
            await put(('tool_call', call_id, 'brama', OPEN), ('interrupted',))
    calls, sent = run(script, DONE)
    assert len(calls) == 1 and 'juz_wykonano' in sent['c']


@pytest.mark.parametrize('second', [{'akcja': 'zamknij'}, {'akcja': 'stop'}, {'akcja': 'stan'}])
def test_a_different_command_stop_and_status_are_never_held_back(second):
    async def script(put, release, session):
        release.set()
        await put(('tool_call', 'a', 'brama', OPEN), ('interrupted',), ('tool_call', 'b', 'brama', second))
    calls, sent = run(script, DONE)
    assert calls == [OPEN, second] and 'juz_wykonano' not in sent['b']


def test_repeating_stop_is_never_held_back():
    async def script(put, release, session):
        release.set()
        await put(('tool_call', 'a', 'brama', {'akcja': 'stop'}), ('interrupted',), ('tool_call', 'b', 'brama', {'akcja': 'stop'}))
    assert len(run(script, DONE)[0]) == 2


@pytest.mark.parametrize('outcome', [{'blad': 'Sterownik bramy: brak odpowiedzi'}, {'wymaga_potwierdzenia': 'Otworzyć bramę?'}])
def test_failed_or_unconfirmed_command_may_be_repeated(outcome):
    async def script(put, release, session):
        release.set()
        await put(('tool_call', 'a', 'brama', OPEN), ('interrupted',), ('tool_call', 'b', 'brama', {**OPEN, 'potwierdzone': True}))
    calls, sent = run(script, lambda args: outcome)
    assert len(calls) == 2 and 'juz_wykonano' not in sent['b']


def test_without_an_interruption_nothing_changes():
    async def script(put, release, session):
        release.set()
        await put(('tool_call', 'a', 'brama', OPEN), ('tool_call', 'b', 'brama', OPEN))
    assert len(run(script, DONE)[0]) == 2


def test_gemini_cancellation_message_is_understood():
    assert list(live_voice.GeminiLive.translate({'toolCallCancellation': {'ids': ['x', 'y']}})) == [('tool_cancelled', ['x', 'y'])]
    assert list(live_voice.GeminiLive.translate({'toolCallCancellation': {}})) == []


@pytest.mark.parametrize('between', [{'akcja': 'zamknij'}, {'akcja': 'stop'}])
@pytest.mark.parametrize('interrupt_first', [True, False])
def test_the_same_command_after_an_opposite_one_is_carried_out(between, interrupt_first):
    first = {'akcja': 'otworz'}

    async def script(put, release, session):
        release.set()
        other = ('tool_call', 'b', 'brama', between)
        await put(('tool_call', 'a', 'brama', first))
        await put(*((('interrupted',), other) if interrupt_first else (other, ('interrupted',))))
        await put(('tool_call', 'c', 'brama', first))

    calls, sent = run(script, lambda args: {'wykonano': args['akcja']})
    assert calls == [first, between, first] and 'juz_wykonano' not in sent['c']


def test_reading_the_state_in_between_does_not_allow_a_second_impulse():
    async def script(put, release, session):
        release.set()
        await put(('tool_call', 'a', 'brama', OPEN), ('interrupted',), ('tool_call', 'b', 'brama', {'akcja': 'stan'}))
        await put(('tool_call', 'c', 'brama', OPEN))

    calls, sent = run(script, DONE)
    assert calls == [OPEN, {'akcja': 'stan'}] and 'juz_wykonano' in sent['c']


def test_two_interrupted_commands_repeated_in_order_are_both_held():
    heat = [{'akcja': 'ustaw', 'temperatura': 19}, {'akcja': 'ustaw', 'temperatura': 21}]

    async def script(put, release, session):
        await put(('tool_call', 'a', 'ogrzewanie', heat[0]), ('tool_call', 'b', 'ogrzewanie', heat[1]), ('interrupted',))
        release.set()
        await put(('tool_call', 'c', 'ogrzewanie', heat[0]))
        await put(('tool_call', 'd', 'ogrzewanie', heat[1]))

    calls, sent = run(script, DONE, 'ogrzewanie')
    assert calls == heat and 'juz_wykonano' in sent['c'] and 'juz_wykonano' in sent['d']


@pytest.mark.parametrize('failed', [{'blad': 'Odczekaj 3 s'}, {'wymaga_potwierdzenia': 'Uruchomić bramę?'}])
def test_an_opposite_command_that_was_not_carried_out_keeps_the_protection(failed):
    close = {'akcja': 'zamknij'}

    async def script(put, release, session):
        release.set()
        await put(('tool_call', 'a', 'brama', OPEN), ('interrupted',), ('tool_call', 'b', 'brama', close))
        await put(('tool_call', 'c', 'brama', OPEN))

    calls, sent = run(script, lambda args: failed if args == close else {'wykonano': 'toggle'})
    assert calls == [OPEN, close] and 'juz_wykonano' in sent['c']


@pytest.mark.parametrize('ok', [True, False])
def test_a_repeat_waits_for_the_opposite_command_still_running(ok):
    close = {'akcja': 'zamknij'}

    async def script(put, release, session):
        release.set()
        await put(('tool_call', 'a', 'brama', OPEN), ('interrupted',))
        release.clear()
        await put(('tool_call', 'b', 'brama', close), ('tool_call', 'c', 'brama', OPEN))
        release.set()

    calls, sent = run(script, lambda args: {'blad': 'x'} if args == close and not ok else {'wykonano': 'toggle'})
    assert calls == ([OPEN, close, OPEN] if ok else [OPEN, close]) and ('juz_wykonano' in sent['c']) is not ok


@pytest.mark.parametrize('at_once', [True, False])
def test_alternating_commands_are_all_carried_out_although_each_was_interrupted(at_once):
    first, second = {'akcja': 'otworz'}, {'akcja': 'zamknij'}

    async def script(put, release, session):
        release.set()
        await put(('tool_call', 'a', 'brama', first), ('interrupted',))
        await put(('tool_call', 'b', 'brama', second), ('interrupted',))
        last = [('tool_call', 'c', 'brama', first), ('tool_call', 'd', 'brama', second)]
        if at_once:
            await put(*last)
        else:
            for event in last:
                await put(event)

    calls, sent = run(script, lambda args: {'wykonano': args['akcja']})
    assert calls == [first, second, first, second] and not any('juz_wykonano' in answer for answer in sent.values())


def test_a_repeated_answer_does_not_erase_that_the_command_was_carried_out():
    first, second = {'akcja': 'otworz'}, {'akcja': 'zamknij'}

    async def script(put, release, session):
        release.set()
        await put(('tool_call', 'a', 'brama', first), ('interrupted',))
        await put(('tool_call', 'b', 'brama', second), ('interrupted',))
        await put(('tool_call', 'c', 'brama', second))
        await put(('tool_call', 'd', 'brama', first))

    calls, sent = run(script, lambda args: {'wykonano': args['akcja']})
    assert calls == [first, second, first] and 'juz_wykonano' in sent['c'] and 'juz_wykonano' not in sent['d']
