"""CL-104: an unfinished intake waits for the next conversation; an operation with an unknown result survives a restart."""
import asyncio
from contextlib import contextmanager
import sqlite3

from fastapi.testclient import TestClient
import httpx
import pytest

from jarvis import intake_draft, intake_flow
from jarvis.intake_journal import KEY as ROW
from jarvis.intake_journal import StoredJournal, TooEarly
from jarvis.main import create_app
from tests.test_intake_flow import JAN, JEEP, SAID, Talk, Workshop, lost
from tests.test_intake_voice import DATA, END, SAVE, YES, talk

SENT = intake_flow.Sent('33333333-3333-4333-8333-333333333333', 'a' * 64, 'gen_demo')
HALF = {'klient': 'Jan Kowalski', 'marka': 'Jeep', 'rejestracja': 'PO1234A'}


def run(scenario):
    return asyncio.run(scenario)


@pytest.fixture
def store(tmp_path):
    @contextmanager
    def db():
        c = sqlite3.connect(tmp_path / 'j.db')
        try:
            yield c
            c.commit()
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()
    with db() as c:
        c.execute('CREATE TABLE device_config(id TEXT PRIMARY KEY, value TEXT NOT NULL, revision INTEGER NOT NULL, updated REAL NOT NULL)')
    return db


def test_the_journal_survives_and_holds_no_customer_data(store):
    journal = StoredJournal(store)
    journal.add(SENT)
    journal.add(SENT)
    assert StoredJournal(store).open() == [SENT]
    with store() as c:
        assert set(__import__('json').loads(c.execute('SELECT value FROM device_config').fetchone()[0])[0]) == {'operation_id', 'plan_sha256', 'generation', 'sent_at'}
    journal.remove('inna')
    journal.remove(SENT.operation_id)
    with store() as c:
        assert journal.open() == [] and c.execute('SELECT COUNT(*) FROM device_config').fetchone()[0] == 0


@pytest.mark.parametrize('text', ['{', '{}', '[1]', '[{"operation_id": "x"}]'])
def test_an_unreadable_journal_stops_saving(store, text):
    async def scenario():
        server = Workshop([JAN], [JEEP])
        talk_ = Talk(server, StoredJournal(store))
        await talk_.intake.update(SAID)
        with store() as c:
            c.execute('INSERT INTO device_config VALUES(?,?,1,0)', (ROW, text))
        with pytest.raises(ValueError):
            await talk_.yes()
        assert server.sent('/intake/commit') == []
    run(scenario())


def test_an_unknown_result_is_settled_after_a_restart(store):
    async def scenario():
        server = Workshop([JAN], [JEEP])
        first = Talk(server, StoredJournal(store))
        await first.intake.update(SAID)
        lost(server, saved=True)
        server.hooks['/operations/{operation_id}'] = lambda r, b: httpx.ConnectError('x')
        await first.yes()
        later = Talk(server, StoredJournal(store))
        assert (await later.intake.update({'klient': 'Ewa Nowak'}))['etap'] == 'nieznany_wynik'
        del server.hooks['/operations/{operation_id}']
        assert (await later.intake.update({'klient': 'Ewa Nowak'}))['poprzednie_przyjecia'][0]['zapisano_w_autologice'] is True
        assert StoredJournal(store).open() == []
    run(scenario())


def test_an_entry_closed_by_the_owner_releases_the_same_conversation(store):
    async def scenario():
        server, journal = Workshop([JAN], [JEEP]), StoredJournal(store)
        talk_ = Talk(server, journal)
        await talk_.intake.update(SAID)
        server.generation = 'gen_next'
        assert (await talk_.yes())['etap'] == 'nieznany_wynik' and (await talk_.intake.update(SAID))['etap'] == 'nieznany_wynik'
        journal.remove(talk_.intake.question)
        assert (await talk_.intake.update({'przebieg': 1000}))['etap'] == 'potwierdz' and (await talk_.yes())['etap'] == 'zapisano'
    run(scenario())


def test_a_yes_after_the_owner_closed_the_entry_asks_afresh(store):
    async def scenario():
        server, journal = Workshop([JAN], [JEEP]), StoredJournal(store)
        talk_ = Talk(server, journal)
        await talk_.intake.update(SAID)
        lost(server, saved=False)
        await talk_.yes()
        old = talk_.intake.question
        journal.remove(old)
        assert (await talk_.yes())['wymaga_potwierdzenia'] is True and talk_.intake.question not in (None, old)
        assert len(talk_.signed) == 1
    run(scenario())


def pair(server, parking, owner='owner'):
    talk_ = Talk(server)
    talk_.intake.attach(parking, owner)
    return talk_


def test_an_unfinished_intake_is_offered_once_and_resumed():
    async def scenario():
        server, parking = Workshop([JAN], [JEEP]), intake_draft.Parking()
        first = pair(server, parking)
        await first.intake.update(HALF)
        await first.intake.close()
        assert pair(server, parking, 'ktoś inny').intake.parking.waiting('ktoś inny') == []
        second = pair(server, parking)
        new = await second.intake.update({'klient': 'Ewa Nowak'})
        assert new['odlozone_przyjecia'] == {'1': 'Jeep PO1234A'} and new['dane'] == {'klient': 'Ewa Nowak'}  # nothing mixed
        assert 'odlozone_przyjecia' not in await second.intake.update({'marka': 'Audi'})
        resumed = await second.intake.resume('1')
        assert resumed['dane'] == HALF and resumed['pytanie'] == 'Co się dzieje z autem?'
        assert [row['auto'] for row in parking.waiting('owner')] == ['Audi']   # the other one waits now
        assert (await second.intake.update({k: SAID[k] for k in ('usterka', 'termin_diagnostyki')}))['etap'] == 'potwierdz'
        assert (await second.yes())['etap'] == 'zapisano'
        gone = await second.intake.resume('7')
        assert gone['etap'] == 'wznow' and gone['odlozone_przyjecia'] == {'1': 'Audi'}
        await second.intake.close()
        assert len(parking.waiting('owner')) == 1   # an empty draft is not kept
    run(scenario())


def test_the_chosen_bay_is_resumed_with_its_own_intake():
    async def scenario():
        server, parking = Workshop([JAN], [JEEP]), intake_draft.Parking()
        first = pair(server, parking)
        await first.intake.update(HALF, bay='Stanowisko 2')
        await first.intake.close()
        second = pair(server, parking)
        await second.intake.update({'klient': 'Ewa Nowak'})
        await second.intake.resume('1')
        assert (await second.intake.update({k: SAID[k] for k in ('usterka', 'termin_diagnostyki')}))['etap'] == 'potwierdz'
        assert server.sent('/intake/preview')[-1]['diagnostic_slot']['bay_ref'] == 'bay_2'
        await second.intake.cancel()
        assert (await second.intake.update(SAID))['etap'] == 'potwierdz'
        assert server.sent('/intake/preview')[-1]['diagnostic_slot']['bay_ref'] == 'bay_1'
    run(scenario())


def test_a_sent_intake_is_not_parked():
    async def scenario():
        server, parking = Workshop([JAN], [JEEP]), intake_draft.Parking()
        talk_ = pair(server, parking)
        await talk_.intake.update(SAID)
        lost(server, saved=True)
        server.hooks['/operations/{operation_id}'] = lambda r, b: httpx.ConnectError('x')
        await talk_.yes()
        await talk_.intake.close()
        assert parking.waiting('owner') == [] and len(talk_.intake.journal.open()) == 1
    run(scenario())


def test_closing_waits_for_a_save_in_progress():
    async def scenario():
        server, parking = Workshop([JAN], [JEEP]), intake_draft.Parking()
        talk_ = pair(server, parking)
        await talk_.intake.update(SAID)
        saving = asyncio.create_task(talk_.yes())
        await asyncio.sleep(0)
        await talk_.intake.close()
        assert (await saving)['etap'] == 'zapisano' and parking.waiting('owner') == [] and server.saved() == 1
    run(scenario())


def test_a_yes_that_comes_while_closing_waits_starts_no_second_save():
    async def scenario():
        server, parking = Workshop([JAN], [JEEP]), intake_draft.Parking()
        talk_ = pair(server, parking)
        await talk_.intake.update(SAID)
        go, commit, calls = asyncio.Event(), talk_.intake.client.commit, []

        async def slow(*args):
            calls.append(1)
            await go.wait()
            return await commit(*args)
        talk_.intake.client.commit = slow
        question = talk_.intake.question
        saving = asyncio.create_task(talk_.yes())
        await asyncio.sleep(0.01)
        closing = asyncio.create_task(talk_.intake.close())
        await asyncio.sleep(0.01)
        assert (await talk_.intake.confirm(question, 'turn_9', 'voice'))['etap'] == 'blad' and not closing.done()
        go.set()
        await closing
        assert (await saving)['etap'] == 'zapisano' and calls == [1] and parking.waiting('owner') == []
    run(scenario())


@pytest.mark.parametrize('why', ['saved', 'vanished'])
def test_an_intake_settled_elsewhere_is_never_offered_for_saving_again(store, why):
    async def scenario():
        server, journal = Workshop([JAN], [JEEP]), StoredJournal(store)
        one, two = Talk(server, journal), Talk(server, journal)
        await one.intake.update(SAID)
        lost(server, saved=True)
        down = lambda r, b: httpx.ConnectError('x')  # noqa: E731
        server.hooks['/operations/{operation_id}'] = down
        await one.yes()
        del server.hooks['/operations/{operation_id}']
        if why == 'saved':   # the other conversation read the receipt and closed the entry
            assert (await two.intake.update({'klient': 'Ewa Nowak'}))['poprzednie_przyjecia'][0]['etap'] == 'zapisano'
        else:                # the entry is gone and nobody knows why
            journal.remove(one.intake.question)
            journal.settled.clear()
        assert journal.open() == []
        server.hooks['/operations/{operation_id}'] = down
        for _ in range(2):
            answer = await one.intake.update(SAID)
            assert answer['etap'] == ('zapisano' if why == 'saved' else 'nieznany_wynik')
            if why == 'saved':
                assert one.intake.draft.fields == {}
                break
        assert len(server.sent('/intake/preview')) == 1 and server.saved() == 1
    run(scenario())


def test_a_late_yes_after_closing_saves_nothing():
    async def scenario():
        server, parking = Workshop([JAN], [JEEP]), intake_draft.Parking()
        talk_ = pair(server, parking)
        await talk_.intake.update(SAID)
        await talk_.intake.close()
        assert (await talk_.yes())['etap'] == 'blad' and server.saved() == 0 and len(parking.waiting('owner')) == 1
    run(scenario())


def test_yes_does_not_confirm_a_resumed_intake_that_was_not_read():
    async def scenario():
        server, parking = Workshop([JAN], [JEEP]), intake_draft.Parking()
        first = pair(server, parking)
        await first.intake.update(SAID)
        old = first.intake.question
        await first.intake.close()
        second = pair(server, parking)
        await second.intake.update({'klient': 'Ewa Nowak'})
        assert (await second.intake.resume('1'))['wymaga_potwierdzenia'] is True and second.intake.question != old
        assert (await second.intake.confirm(old, 'turn_1', 'voice'))['etap'] == 'blad' and server.saved() == 0
    run(scenario())


def test_the_conversation_parks_what_was_dictated(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(intake_draft.Parking, 'park', lambda self, owner, draft: seen.append((owner, dict(draft.fields))) or True)
    talk(tmp_path, [{'akcja': 'dane', **HALF}], [END])
    assert len(seen) == 1 and seen[0][0] and seen[0][1] == HALF


def test_resuming_by_voice_with_other_data_at_once_is_refused(tmp_path):
    server, script, _ = talk(tmp_path, [{'akcja': 'dane', 'wznow': '1', 'klient': 'Ewa'}], [{'akcja': 'zapisz', 'wznow': '1'}], [END])
    assert script.answers[0]['blad'].startswith('Najpierw') and script.answers[1]['etap'] == 'wznow' and server.saved() == 0


# --------------------------------------------------------------------------- the owner checked in AutoLogika himself

class Watch:
    now = 1000.0
    def __call__(self): return self.now


async def stuck(store, watch):
    """A conversation whose save got lost and cannot be asked about."""
    server = Workshop([JAN], [JEEP])
    journal = StoredJournal(store, watch)
    talk_ = Talk(server, journal)
    await talk_.intake.update(SAID)
    lost(server, saved=False)
    server.hooks['/operations/{operation_id}'] = lambda r, b: httpx.ConnectError('x')
    await talk_.yes()
    return server, journal, talk_


def test_the_owner_cannot_decide_while_the_save_may_still_arrive(store):
    async def scenario():
        watch = Watch()
        _, journal, _ = await stuck(store, watch)
        row, = journal.unresolved()
        assert row['wait_seconds'] == 600 and row['sent_at'].endswith('Z')
        watch.now += 599
        with pytest.raises(TooEarly):
            journal.checked(row['id'], False)
        assert journal.open()
        watch.now += 1
        assert journal.checked(row['id'], False) and journal.open() == [] and not journal.checked(row['id'], False)
        journal.add(SENT)
        again = StoredJournal(store, watch)   # after a restart the time counts from the start, whatever the clock says
        assert again.unresolved()[0]['wait_seconds'] == 600
    run(scenario())


def test_an_order_found_in_autologika_is_not_saved_again(store):
    async def scenario():
        watch = Watch()
        server, journal, talk_ = await stuck(store, watch)
        watch.now += 600
        old = talk_.intake.question
        journal.checked(old, True)
        server.hooks.clear()
        assert (await talk_.yes())['etap'] == 'dane' and talk_.intake.draft.fields == {}   # a late "tak" starts anew
        assert (await talk_.intake.update({'klient': 'Ewa Nowak'}))['dane'] == {'klient': 'Ewa Nowak'}
        assert len(talk_.signed) == 1
    run(scenario())


def test_an_order_missing_in_autologika_can_be_confirmed_again(store):
    async def scenario():
        watch = Watch()
        server, journal, talk_ = await stuck(store, watch)
        watch.now += 600
        journal.checked(talk_.intake.question, False)
        server.hooks.clear()
        assert (await talk_.intake.update())['wymaga_potwierdzenia'] is True and (await talk_.yes())['etap'] == 'zapisano'
    run(scenario())


def test_the_panel_endpoints(tmp_path):
    key = 'intake-owner-key-32-characters-xx'
    head = {'X-Jarvis-Key': key}
    app = create_app(tmp_path / 'j.db', key)
    with TestClient(app) as client:
        url = '/api/v1/intake/unresolved'
        assert client.get(url).status_code == 401 and client.post(url + '/x', json={'found': True}).status_code == 401
        assert client.get(url, headers=head).json() == {'items': []}
        app.state.intake_journal.add(SENT)
        assert [row['id'] for row in client.get(url, headers=head).json()['items']] == [SENT.operation_id]
        early = client.post(f'{url}/{SENT.operation_id}', json={'found': True}, headers=head)
        assert early.status_code == 409 and '10 min' in early.text
        app.state.intake_journal.attempts[SENT.operation_id] -= 601
        assert client.post(f'{url}/{SENT.operation_id}', json={'found': True}, headers=head).json() == {'items': []}
        assert client.post(f'{url}/{SENT.operation_id}', json={'found': True}, headers=head).status_code == 404
