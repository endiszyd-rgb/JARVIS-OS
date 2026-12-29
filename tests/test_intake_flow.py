"""CL-104: dictated intake → AutoLogika Bridge → receipt, against the contract mock (every request and answer is validated)."""
import asyncio
from datetime import datetime, timezone

import httpx
import pytest

from jarvis import bridge, intake_flow, owner_proof
from tests.test_bridge import NOW, OWNER, Mock

JAN = {'ref': 'customer_1', 'version': 2, 'name': 'Jan Kowalski', 'phone_hint': '***200'}
ADAM = {'ref': 'customer_2', 'version': 1, 'name': 'Adam Kowalski'}
JEEP = {'ref': 'vehicle_1', 'version': 3, 'make': 'Jeep', 'model': 'Cherokee', 'plate': 'PO1234A', 'vin_hint': '123456', 'customer_ref': 'customer_1'}
SAID = {'klient': 'Jan Kowalski', 'marka': 'Jeep', 'rejestracja': 'PO 1234A', 'usterka': 'stuka z przodu', 'termin_diagnostyki': '2027-01-05 08:00'}
BAYS = [{'ref': 'lift_1', 'label': 'Podnośnik', 'type': 'LIFT'}, {'ref': 'bay_1', 'label': 'Stanowisko 1', 'type': 'BAY'}, {'ref': 'bay_2', 'label': 'Stanowisko 2', 'type': 'BAY'}]


class Workshop(Mock):
    def __init__(self, customers=(), vehicles=(), busy=()):
        super().__init__()
        self.customers, self.vehicles, self.busy = list(customers), list(vehicles), dict.fromkeys(busy, 'OCCUPIED')
        self.hooks = {'/customers/search': self.find_customer, '/vehicles/search': self.find_vehicle, '/calendar/check': self.check,
                      '/calendar/resources': lambda r, b: (200, {'resources': BAYS}), '/intake/preview': self.expiring}
        self.ttl = 300

    def find_customer(self, request, body):
        rows = [c for c in self.customers if (body['query'].lower() in c['name'].lower() if body['field'] == 'name' else c.get('phone_hint', '-')[-3:] == body['query'][-3:])]
        return 200, {'matches': rows, 'truncated': False}

    def find_vehicle(self, request, body):
        rows = [v for v in self.vehicles if (v.get('plate') == body['query'] if body['field'] == 'plate' else body['query'].endswith(v.get('vin_hint', '-')))]
        return 200, {'matches': rows, 'truncated': False}

    def check(self, request, body):
        code = self.busy.get(body['bay_ref'])
        return 200, {'available': not code, 'conflicts': [{'code': code, 'resource_ref': body['bay_ref']}] if code else []}

    def expiring(self, request, body):
        status, preview = self.answer('/intake/preview', '/intake/preview', request, body)
        preview['expires_at'] = datetime.fromtimestamp(self.now + self.ttl, timezone.utc).isoformat()
        return status, preview

    def sent(self, path):
        return [row[2] for row in self.requests if row[1] == path]


class Talk:
    """One conversation with a clock that can be moved."""

    def __init__(self, server, journal=None):
        self.server, self.signed, self.time = server, [], NOW
        client = server.client(clock=lambda: self.time)
        self.intake = intake_flow.Intake(client, self.sign, journal=journal, clock=lambda: self.time)

    def sign(self, preview, turn_id, channel, expires):
        self.signed.append((preview.operation_id, turn_id, channel))
        return owner_proof.issue(OWNER, now=self.time, preview_expires=expires, kid='owner-1', workshop_id='workshop_demo', provider_id='provider_demo',
                                 generation=preview.generation, principal_id='jarvis_demo', operation_id=preview.operation_id, plan_sha256=preview.plan_sha256,
                                 owner_id='owner_demo', session_id='session_demo', turn_id=turn_id, channel=channel)

    def wait(self, seconds):
        self.time += seconds
        self.server.now += seconds

    async def yes(self):
        return await self.intake.confirm(self.intake.question, 'turn_7', 'voice')


def run(scenario):
    return asyncio.run(scenario)


def test_known_customer_and_car_are_taken_in_after_one_yes():
    async def scenario():
        server = Workshop([JAN, ADAM], [JEEP], busy=['bay_1'])
        talk = Talk(server)
        first = await talk.intake.update({'klient': 'Jan Kowalski', 'rejestracja': 'po 1234a'})
        assert (first['etap'], first['pytanie']) == ('dane', 'Co się dzieje z autem?')  # the make is known from the database
        assert (await talk.intake.update({'usterka': 'stuka z przodu', 'przebieg': '182 000'}))['etap'] == 'termin'
        asked = await talk.intake.update({'termin_diagnostyki': '2027-01-05 08:00'})
        assert asked['wymaga_potwierdzenia'] is True and asked['zapisano_w_autologice'] is False
        assert 'stuka z przodu' in asked['pytanie'] and '5 stycznia 2027, od 08:00 do 09:00' in asked['pytanie'] and asked['pytanie'].endswith('Zapisać?')
        assert server.saved() == 0 and talk.signed == []
        plan = server.sent('/intake/preview')[0]
        assert plan['customer'] == {'mode': 'existing', 'ref': 'customer_1', 'version': 2} and plan['vehicle'] == {'mode': 'existing', 'ref': 'vehicle_1', 'version': 3}
        assert plan['order'] == {'title': 'stuka z przodu', 'complaint': 'stuka z przodu', 'priority': 'NORMALNY', 'mileage': 182000}
        assert plan['diagnostic_slot'] == {'start_at': '2027-01-05T08:00:00+01:00', 'end_at': '2027-01-05T09:00:00+01:00', 'bay_ref': 'bay_2'}  # bay_1 is busy
        done = await talk.yes()
        assert done['etap'] == 'zapisano' and done['zapisano_w_autologice'] is True and done['numer_zlecenia'] and server.saved() == 1
        assert talk.signed[0][1:] == ('turn_7', 'voice') and talk.intake.journal.open() == [] and talk.intake.draft.fields == {}
        assert (await talk.yes())['etap'] == 'blad' and server.saved() == 1  # nothing is open any more
    run(scenario())


def test_a_new_customer_with_a_new_car():
    async def scenario():
        server = Workshop()
        talk = Talk(server)
        assert (await talk.intake.update({**SAID, 'model': 'Cherokee', 'telefon': '600 100 200'}))['etap'] == 'potwierdz'
        plan = server.sent('/intake/preview')[0]
        assert plan['customer'] == {'mode': 'new', 'name': 'Jan Kowalski', 'phone': '600100200'}
        assert plan['vehicle'] == {'mode': 'new', 'make': 'Jeep', 'model': 'Cherokee', 'plate': 'PO1234A'}
        assert (await talk.yes())['etap'] == 'zapisano'
    run(scenario())


def test_an_unknown_car_needs_its_make():
    async def scenario():
        talk = Talk(Workshop())
        answer = await talk.intake.update({k: v for k, v in SAID.items() if k != 'marka'})
        assert answer['pytanie'].startswith('Jaka marka')
    run(scenario())


@pytest.mark.parametrize('pick, mode', [('Jan Kowalski, telefon ***200', 'existing'), ('nowy klient: Kowalski', 'new')])
def test_similar_customers_are_a_question_not_a_guess(pick, mode):
    async def scenario():
        server = Workshop([JAN, ADAM])
        talk = Talk(server)
        asked = await talk.intake.update({**SAID, 'klient': 'Kowalski'})
        assert asked['etap'] == 'klient' and len(asked['do_wyboru']) == 3 and not server.sent('/intake/preview')
        assert (await talk.intake.update(choice='99'))['etap'] == 'wybor'
        key = next(k for k, text in asked['do_wyboru'].items() if text == pick)
        assert (await talk.intake.update(choice=key))['etap'] == 'potwierdz'
        assert server.sent('/intake/preview')[0]['customer']['mode'] == mode
    run(scenario())


def test_name_and_phone_of_one_customer_are_enough():
    async def scenario():
        server = Workshop([JAN, ADAM])
        assert (await Talk(server).intake.update({**SAID, 'klient': 'Kowalski', 'telefon': '600100200'}))['etap'] == 'potwierdz'
        assert server.sent('/intake/preview')[0]['customer']['ref'] == 'customer_1'
    run(scenario())


def test_a_plate_of_a_different_car_is_checked_with_the_owner():
    async def scenario():
        server = Workshop([JAN], [{**JEEP, 'make': 'BMW', 'model': '320'}])
        talk = Talk(server)
        asked = await talk.intake.update(SAID)
        assert asked['etap'] == 'auto' and 'BMW 320' in asked['pytanie'] and 'marka' in asked['pytanie']
        assert (await talk.intake.update({'rejestracja': 'PO 9999B'}))['etap'] == 'klient'  # corrected: a new car, so which Kowalski?
        assert (await talk.intake.update(choice=next(iter(asked['do_wyboru']))))['etap'] == 'wybor'  # the old list is gone
    run(scenario())


def test_somebody_elses_car_is_not_reassigned():
    async def scenario():
        server = Workshop([JAN, ADAM], [JEEP])
        asked = await Talk(server).intake.update({**SAID, 'klient': 'Adam Kowalski'})
        assert asked['etap'] == 'klient' and 'innego klienta' in asked['pytanie'] and 'do_wyboru' not in asked and not server.sent('/intake/preview')
    run(scenario())


def test_a_different_phone_of_a_known_customer_is_mentioned():
    async def scenario():
        asked = await Talk(Workshop([JAN], [JEEP])).intake.update({**SAID, 'telefon': '600100999'})
        assert asked['etap'] == 'potwierdz' and 'telefon nie zostanie zapisany' in asked['uwagi'][0]
    run(scenario())


@pytest.mark.parametrize('code, text', [('OCCUPIED', 'jest zajęty'), ('OUTSIDE_CALENDAR', 'poza godzinami')])
def test_no_free_bay_asks_for_another_time(code, text):
    async def scenario():
        server = Workshop([JAN], [JEEP], busy=['bay_1', 'bay_2'])
        server.busy = dict.fromkeys(server.busy, code)
        talk = Talk(server)
        asked = await talk.intake.update(SAID)
        assert asked['etap'] == 'termin' and text in asked['pytanie']
    run(scenario())


def test_the_owner_may_name_a_bay():
    async def scenario():
        server = Workshop([JAN], [JEEP])
        talk = Talk(server)
        assert (await talk.intake.update(SAID, bay='stanowisko 2'))['etap'] == 'potwierdz'
        assert server.sent('/intake/preview')[0]['diagnostic_slot']['bay_ref'] == 'bay_2'
        assert (await talk.intake.update(bay='stanowisko'))['etap'] == 'stanowisko'
    run(scenario())


def test_a_correction_cancels_the_question():
    async def scenario():
        server = Workshop([JAN], [JEEP])
        talk = Talk(server)
        await talk.intake.update(SAID)
        old = talk.intake.question
        asked = await talk.intake.update({'usterka': 'nie odpala'})
        assert 'nie odpala' in asked['pytanie'] and talk.intake.question != old
        assert (await talk.intake.confirm(old, 'turn_7', 'voice'))['etap'] == 'blad' and server.saved() == 0 and talk.signed == []
        refused = await talk.intake.update({'przebieg': 'dużo'})
        assert refused['odrzucono'] and talk.intake.question is not None  # nothing changed: there was no mileage
        await talk.intake.update({'termin_diagnostyki': 'jutro'})
        assert talk.intake.question is None
    run(scenario())


def test_repeating_the_call_does_not_replace_the_question():
    async def scenario():
        server = Workshop([JAN], [JEEP])
        talk = Talk(server)
        await talk.intake.update(SAID)
        old = talk.intake.question
        await talk.intake.update(SAID)
        assert talk.intake.question == old and len(server.sent('/intake/preview')) == 1
    run(scenario())


def test_a_late_yes_asks_again_about_a_fresh_preview():
    async def scenario():
        server = Workshop([JAN], [JEEP])
        talk = Talk(server)
        await talk.intake.update(SAID)
        old = talk.intake.question
        talk.wait(298)
        assert (await talk.yes())['wymaga_potwierdzenia'] is True
        assert talk.intake.question not in (None, old) and talk.signed == [] and server.saved() == 0
    run(scenario())


def lost(server, *, saved):
    """The commit answer gets lost, before or after AutoLogika saved it."""
    def hook(request, body):
        if saved:
            server.answer('/intake/commit', '/intake/commit', request, body)
        return httpx.ReadTimeout('x')
    server.hooks['/intake/commit'] = hook


def test_a_lost_answer_is_looked_up():
    async def scenario():
        server = Workshop([JAN], [JEEP])
        talk = Talk(server)
        await talk.intake.update(SAID)
        lost(server, saved=True)
        assert (await talk.yes())['etap'] == 'zapisano' and server.saved() == 1
    run(scenario())


def test_an_unknown_result_blocks_the_next_intake_until_it_is_known():
    async def scenario():
        server, journal = Workshop([JAN], [JEEP]), intake_flow.Journal()
        talk = Talk(server, journal)
        await talk.intake.update(SAID)
        lost(server, saved=True)
        server.hooks['/operations/{operation_id}'] = lambda r, b: httpx.ConnectError('x')
        assert (await talk.yes())['zapisano_w_autologice'] is None
        assert [set(vars(row)) for row in journal.open()] == [{'operation_id', 'plan_sha256', 'generation'}]
        later = Talk(server, journal)  # JARVIS restarted, another conversation
        assert (await later.intake.update({'klient': 'Adam Kowalski'}))['etap'] == 'nieznany_wynik' and not later.intake.draft.fields
        assert (await later.intake.cancel())['etap'] == 'nieznany_wynik'
        del server.hooks['/operations/{operation_id}']
        answer = await later.intake.update({'klient': 'Adam Kowalski'})
        assert answer['etap'] == 'dane' and answer['dane'] == {'klient': 'Adam Kowalski'} and journal.open() == []
        assert [row['etap'] for row in answer['poprzednie_przyjecia']] == ['zapisano']
        assert 'poprzednie_przyjecia' not in await later.intake.update({'marka': 'Audi'})  # said once
    run(scenario())


def test_not_saved_after_a_lost_request_may_only_be_confirmed_again_until_it_expires():
    async def scenario():
        server = Workshop([JAN], [JEEP])
        talk = Talk(server)
        await talk.intake.update(SAID)
        operation = talk.intake.question
        lost(server, saved=False)
        assert (await talk.yes())['wymaga_potwierdzenia'] is True
        changed = await talk.intake.update({'usterka': 'nie odpala'})  # a delayed copy could still save the old content
        assert changed['wymaga_potwierdzenia'] is True and 'stuka' in changed['pytanie'] and talk.intake.question == operation
        talk.wait(299)
        assert (await talk.intake.update({'usterka': 'nie odpala'}))['etap'] == 'nieznany_wynik'
        server.operations[operation]['state'] = 'EXPIRED'
        asked = await talk.intake.update({'usterka': 'nie odpala'})
        assert 'nie odpala' in asked['pytanie'] and talk.intake.question != operation
        del server.hooks['/intake/commit']
        assert (await talk.yes())['etap'] == 'zapisano' and server.saved() == 1
    run(scenario())


def test_a_clear_refusal_lets_the_owner_change_the_time():
    async def scenario():
        server = Workshop([JAN], [JEEP])
        talk = Talk(server)
        await talk.intake.update(SAID)
        server.hooks['/intake/commit'] = lambda r, b: server.error(409, 'SLOT_CONFLICT')
        refused = await talk.yes()
        assert refused['blad'] == 'Ten termin jest zajęty' and talk.intake.journal.open() == []
        del server.hooks['/intake/commit']
        assert (await talk.intake.update({'termin_diagnostyki': '2027-01-05 12:00'}))['etap'] == 'potwierdz'
        assert (await talk.yes())['etap'] == 'zapisano'
    run(scenario())


def test_an_open_order_of_the_same_car_is_shown():
    async def scenario():
        server = Workshop([JAN], [JEEP])
        server.hooks['/intake/preview'] = lambda r, b: server.error(409, 'ACTIVE_ORDER_EXISTS', existing_order={'ref': 'order_1', 'order_number': 41, 'label': 'Jeep, hamulce'})
        answer = await Talk(server).intake.update(SAID)
        assert answer['etap'] == 'blad' and answer['istniejace_zlecenie'] == {'numer': 41, 'opis': 'Jeep, hamulce'}
    run(scenario())


def test_a_changed_database_during_the_save_blocks_until_it_is_checked():
    async def scenario():
        server = Workshop([JAN], [JEEP])
        talk = Talk(server)
        await talk.intake.update(SAID)
        server.generation = 'gen_next'
        assert (await talk.yes())['etap'] == 'nieznany_wynik' and server.saved() == 0
        assert len(talk.intake.journal.open()) == 1 and (await talk.intake.update())['etap'] == 'nieznany_wynik'
        later = Talk(server, talk.intake.journal)  # also after a restart, until the owner has checked
        assert (await later.intake.update(SAID))['etap'] == 'nieznany_wynik'
        talk.intake.journal.remove(talk.intake.question)
        assert (await later.intake.update(SAID))['etap'] == 'potwierdz' and (await later.yes())['etap'] == 'zapisano'
    run(scenario())


def test_read_only_is_said_before_the_dictation():
    async def scenario():
        server = Workshop([JAN], [JEEP])
        server.mode = 'READ_ONLY'
        assert (await Talk(server).intake.update({'klient': 'Jan'}))['blad'] == bridge.MESSAGES['NOT_ALLOWED']
    run(scenario())


def test_an_interrupted_caller_does_not_stop_the_saving():
    async def scenario():
        server = Workshop([JAN], [JEEP])
        talk = Talk(server)
        await talk.intake.update(SAID)
        call = asyncio.create_task(talk.yes())
        await asyncio.sleep(0)
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call
        after = await talk.intake.update({'klient': 'Adam Kowalski'})
        assert server.saved() == 1 and talk.intake.journal.open() == [] and after['etap'] == 'dane'
        assert [row['etap'] for row in after['poprzednie_przyjecia']] == ['zapisano']  # the owner still hears about it
    run(scenario())


def test_nothing_is_sent_when_the_journal_cannot_be_written():
    class Broken(intake_flow.Journal):
        def add(self, sent):
            raise OSError('disk')

    async def scenario():
        server = Workshop([JAN], [JEEP])
        talk = Talk(server, Broken())
        await talk.intake.update(SAID)
        with pytest.raises(OSError):
            await talk.yes()
        assert server.sent('/intake/commit') == [] and server.saved() == 0
    run(scenario())


def test_a_list_made_for_the_old_plate_cannot_bring_the_old_car_back():
    async def scenario():
        server = Workshop([JAN], [{**JEEP, 'make': 'BMW'}])
        talk = Talk(server)
        said = {**SAID, 'telefon': '600100200'}
        old = (await talk.intake.update(said))['do_wyboru']
        asked = await talk.intake.update({'rejestracja': 'PO9999B'})
        assert asked['etap'] == 'potwierdz' and server.sent('/intake/preview')[-1]['vehicle']['mode'] == 'new'
        assert (await talk.intake.update(choice=next(iter(old))))['etap'] == 'wybor' and len(server.sent('/intake/preview')) == 1
        talk = Talk(server)
        old = (await talk.intake.update(said))['do_wyboru']
        assert (await talk.intake.update({'rejestracja': 'PO9999B', 'przebieg': 'dużo'}, choice=next(iter(old))))['etap'] == 'wybor'
        assert talk.intake.vehicle is None
    run(scenario())


OTHER = {**SAID, 'klient': 'Ewa Nowak', 'marka': 'Audi', 'rejestracja': 'PO5555C', 'termin_diagnostyki': '2027-01-05 12:00'}


@pytest.mark.parametrize('saved', [True, False])
def test_two_open_conversations_do_not_save_past_an_unknown_result(saved):
    async def scenario():
        server, journal = Workshop([JAN], [JEEP]), intake_flow.Journal()
        one, two = Talk(server, journal), Talk(server, journal)
        await one.intake.update(SAID)
        await two.intake.update(OTHER)
        lost(server, saved=saved)
        server.hooks['/operations/{operation_id}'] = lambda r, b: httpx.ConnectError('x')
        assert (await one.yes())['etap'] == 'nieznany_wynik'
        del server.hooks['/intake/commit']
        assert (await two.yes())['etap'] == 'nieznany_wynik' and two.signed == [] and server.saved() == saved
        del server.hooks['/operations/{operation_id}']
        answer = await two.yes()
        if saved:  # settled: his "tak" goes through and the other result is told as well
            assert answer['etap'] == 'zapisano' and len(answer['poprzednie_przyjecia']) == 1 and server.saved() == 2
        else:
            assert answer['etap'] == 'nieznany_wynik' and server.saved() == 0
            assert (await one.yes())['etap'] == 'zapisano' and (await two.yes())['etap'] == 'zapisano'
    run(scenario())


def test_nothing_is_sent_while_another_intake_is_on_its_way():
    async def scenario():
        server, journal = Workshop([JAN], [JEEP]), intake_flow.Journal()
        one, two = Talk(server, journal), Talk(server, journal)
        await one.intake.update(SAID)
        await two.intake.update(OTHER)
        go, commit = asyncio.Event(), one.intake.client.commit

        async def slow(*args):
            await go.wait()
            return await commit(*args)
        one.intake.client.commit = slow
        first = asyncio.create_task(one.yes())
        await asyncio.sleep(0.01)
        assert (await two.yes())['etap'] == 'nieznany_wynik' and two.signed == []
        go.set()
        assert (await first)['etap'] == 'zapisano' and (await two.yes())['etap'] == 'zapisano' and server.saved() == 2
    run(scenario())


@pytest.mark.parametrize('again', ['yes', 'update'])
@pytest.mark.parametrize('told_elsewhere', [False, True])
def test_a_saved_intake_is_recognised_after_its_preview_expired(again, told_elsewhere):
    async def scenario():
        server, journal = Workshop([JAN], [JEEP]), intake_flow.Journal()
        talk = Talk(server, journal)
        await talk.intake.update(SAID)
        lost(server, saved=True)
        server.hooks['/operations/{operation_id}'] = lambda r, b: httpx.ConnectError('x')
        assert (await talk.yes())['etap'] == 'nieznany_wynik'
        del server.hooks['/operations/{operation_id}']
        talk.wait(400)
        if told_elsewhere:  # another conversation asked first and closed the entry
            assert len((await Talk(server, journal).intake.update({'klient': 'Ewa Nowak'}))['poprzednie_przyjecia']) == 1 and journal.open() == []
        answer = await (talk.yes() if again == 'yes' else talk.intake.update({'usterka': 'stuka z przodu'}))
        assert answer['etap'] == 'zapisano' and talk.intake.draft.fields == {} and talk.intake.question is None
        assert len(server.sent('/intake/preview')) == 1 and server.saved() == 1
        assert (await talk.intake.update({'klient': 'Ewa Nowak'}))['etap'] == 'dane'
    run(scenario())


@pytest.mark.parametrize('skew', [-20, 20])
def test_a_preview_must_still_be_valid_by_both_clocks(skew):
    async def scenario():
        server = Workshop([JAN], [JEEP])
        talk = Talk(server)
        talk.time -= skew  # the server's clock is ahead by ``skew``
        await talk.intake.update(SAID)
        old = talk.intake.question
        talk.wait(290 if skew < 0 else 296)
        assert (await talk.yes())['wymaga_potwierdzenia'] is True and talk.intake.question != old and talk.signed == []
        assert (await talk.yes())['etap'] == 'zapisano'
    run(scenario())


def test_clocks_too_far_apart_are_reported_before_the_question():
    async def scenario():
        talk = Talk(Workshop([JAN], [JEEP]))
        talk.time += 400
        answer = await talk.intake.update(SAID)
        assert answer['blad'] == bridge.MESSAGES['CLOCK_SKEW'] and talk.intake.question is None
    run(scenario())


def test_a_preview_that_expires_during_the_lookup_of_another_intake_is_not_signed():
    async def scenario():
        server, journal = Workshop([JAN], [JEEP]), intake_flow.Journal()
        talk = Talk(server, journal)
        await talk.intake.update(SAID)
        old = talk.intake.question
        journal.add(intake_flow.Sent('33333333-3333-4333-8333-333333333333', 'a' * 64, 'gen_demo'))
        talk.wait(294)

        def slow(request, body):
            talk.wait(7)
            return 200, {'state': 'EXPIRED', 'operation_id': '33333333-3333-4333-8333-333333333333'}
        server.hooks['/operations/{operation_id}'] = slow
        assert (await talk.yes())['wymaga_potwierdzenia'] is True and talk.intake.question != old and talk.signed == []
    run(scenario())


@pytest.mark.parametrize('error', ['GENERATION_CHANGED', 'RECOVERY_REQUIRED'])
def test_a_refusal_about_the_database_with_a_failed_lookup_stays_open(error):
    async def scenario():
        server = Workshop([JAN], [JEEP])
        talk = Talk(server)
        await talk.intake.update(SAID)
        server.hooks['/intake/commit'] = lambda r, b: server.error(409, error)
        server.hooks['/operations/{operation_id}'] = lambda r, b: httpx.ConnectError('x')
        assert (await talk.yes())['zapisano_w_autologice'] is None and len(talk.intake.journal.open()) == 1
    run(scenario())


@pytest.mark.parametrize('path, rows, stage', [('/vehicles/search', [], 'auto'), ('/vehicles/search', [JEEP], 'auto'), ('/customers/search', [], 'klient')])
def test_a_cut_list_is_never_taken_as_the_whole_answer(path, rows, stage):
    async def scenario():
        server = Workshop([JAN])
        server.hooks[path] = lambda r, b: (200, {'matches': rows, 'truncated': True})
        asked = await Talk(server).intake.update(SAID)
        assert asked['etap'] == stage and 'tylko część' in asked['pytanie'] and not server.sent('/intake/preview')
    run(scenario())
