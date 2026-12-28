"""CL-104: intake dictated in several sentences — checking, corrections, and handing over an unfinished draft."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest

from jarvis import intake_draft, live_voice
from jarvis.intake_draft import WARSAW, Draft, Parking

NOW = datetime(2026, 12, 28, 9, 0, tzinfo=WARSAW)
FULL = {'klient': 'Jan  Testowy', 'marka': 'Jeep', 'rejestracja': 'po 1234a', 'usterka': 'Stuka z przodu'}


def test_several_sentences_ask_for_what_is_missing():
    draft = Draft()
    assert draft.status()['pytanie'] == 'Kto jest klientem?'
    draft.update({'marka': 'Jeep', 'model': 'Cherokee'}, NOW)
    draft.update({'klient': 'Jan  Testowy', 'telefon': '+48 500-600-700'}, NOW)
    assert draft.status()['brakuje'] == ['rejestracja', 'usterka']
    draft.update({'vin': 'wvwzzz1kzbw000001', 'usterka': 'Stuka'}, NOW)  # a VIN is enough without the plate
    done = draft.status()
    assert done['brakuje'] == [] and 'pytanie' not in done and done['zapisano_w_autologice'] is False
    assert done['dane'] == {'marka': 'Jeep', 'model': 'Cherokee', 'klient': 'Jan Testowy', 'telefon': '+48500600700',
                            'vin': 'WVWZZZ1KZBW000001', 'usterka': 'Stuka'}


def test_a_refused_correction_does_not_leave_the_value_the_owner_called_wrong():
    draft = Draft()
    draft.update(FULL, NOW)
    before = draft.digest()
    result = draft.update({'rejestracja': 'nie wiem', 'przebieg': '182 000 km'}, NOW)
    assert 'rejestracja' in result['odrzucono'] and result['przyjeto'] == {'przebieg': 182000}
    assert draft.status()['brakuje'] == ['rejestracja']
    with pytest.raises(ValueError):
        draft.digest()
    draft.update({'rejestracja': 'PO1235A'}, NOW)
    assert draft.digest() != before


def test_digest_changes_with_every_correction_even_back_to_the_same_text():
    draft = Draft()
    draft.update(FULL, NOW)
    first = draft.digest()
    draft.update({'klient': 'Jan Testowy'}, NOW)
    assert draft.digest() == first            # nothing changed
    draft.update({'usterka': 'Cieknie'}, NOW)
    draft.update({'usterka': 'Stuka z przodu'}, NOW)
    assert draft.digest() != first            # the old confirmation is not revived
    other = Draft()
    other.update(FULL, NOW)
    assert other.digest() != first


@pytest.mark.parametrize('field,value', [
    ('rejestracja', 'ABC'), ('rejestracja', 'PO1234567890'), ('vin', 'WVWZZZ1KZBW00000'), ('vin', 'WVWZZZ1KZBWO00001'),
    ('telefon', '12345'), ('telefon', 'pięćset'), ('przebieg', -1), ('przebieg', 1.5), ('przebieg', True), ('przebieg', 'dużo'),
    ('przebieg', float('nan')), ('przebieg', float('inf')), ('przebieg', []), ('klient', '  '), ('klient', ['Jan']), ('klient', {'a': 1}), ('usterka', True), ('marka', 5), ('rejestracja', 1234), ('telefon', 500600700), ('usterka', 'x' * 2001), ('cena', 100),
    ('termin_diagnostyki', '2026-12-29'), ('termin_diagnostyki', '2026-12-28 08:59'), ('termin_diagnostyki', '2026-02-30 10:00'),
    ('termin_diagnostyki', '2027-03-28 02:30'), ('termin_diagnostyki', '2027-10-31 02:30'), ('termin_diagnostyki', '2028-12-29 10:00')])
def test_wrong_values_are_refused_with_a_reason(field, value):
    draft = Draft()
    result = draft.update({field: value}, NOW)
    assert result['przyjeto'] == {} and result['odrzucono'][field] and draft.fields == {} and draft.revision == 0


def test_appointment_is_local_time():
    draft = Draft()
    draft.update({'termin_diagnostyki': '2026-12-29 10:30'}, NOW)
    assert draft.fields['termin_diagnostyki'] == '2026-12-29T10:30'
    draft.update({'termin_diagnostyki': None}, NOW)
    assert draft.fields == {}


def test_unfinished_draft_goes_to_exactly_one_later_conversation_of_the_same_owner():
    clock = [0.0]
    parking, draft = Parking(lambda: clock[0]), Draft()
    assert parking.park('owner', draft) is False       # nothing was said
    draft.update({'marka': 'Jeep', 'rejestracja': 'PO1234A'}, NOW)
    assert parking.park('owner', draft) is True
    assert parking.waiting('owner') == [{'id': draft.id, 'auto': 'Jeep PO1234A', 'brakuje': ['klient', 'usterka']}]
    assert parking.waiting('other') == [] and parking.take('other', draft.id) is None
    with ThreadPoolExecutor(8) as pool:
        taken = list(pool.map(lambda _: parking.take('owner', draft.id), range(16)))
    handed, = [d for d in taken if d]
    assert (handed.id, handed.fields, handed.revision) == (draft.id, draft.fields, draft.revision) and parking.waiting('owner') == []
    parking.park('owner', handed)
    clock[0] = intake_draft.TTL_SECONDS + 1
    assert parking.take('owner', draft.id) is None and parking.drafts == {}


def test_parking_twice_still_hands_the_draft_over_once():
    parking, draft = Parking(), Draft()
    draft.update({'marka': 'Jeep'}, NOW)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda _: parking.park('owner', draft), range(16)))
        assert len(parking.waiting('owner')) == 1
        taken = list(pool.map(lambda _: parking.take('owner', draft.id), range(16)))
    assert sum(d is not None for d in taken) == 1


def test_the_previous_conversation_cannot_bring_a_handed_over_draft_back():
    parking, old = Parking(), Draft()
    old.update(FULL, NOW)
    parking.park('owner', old)
    new = parking.take('owner', old.id)
    assert parking.park('owner', old) is False and parking.take('owner', old.id) is None
    for action in (lambda: old.update({'marka': 'Fiat'}, NOW), old.digest):
        with pytest.raises(ValueError):
            action()
    new.update({'marka': 'Skoda'}, NOW)
    assert old.fields['marka'] == 'Jeep' and new.digest()


def test_a_late_update_cannot_change_a_parked_draft():
    parking, old = Parking(), Draft()
    old.update(FULL, NOW)
    parking.park('owner', old)
    with pytest.raises(ValueError):
        old.update({'marka': 'Fiat'}, NOW)
    old.fields['marka'] = 'Fiat'  # even reaching into the old object changes nothing
    assert parking.take('owner', old.id).fields['marka'] == 'Jeep'


def test_update_racing_with_parking_is_either_kept_or_refused():
    for _ in range(50):
        parking, draft = Parking(), Draft()
        draft.update({'marka': 'Jeep'}, NOW)

        def correct():
            try:
                draft.update({'marka': 'Fiat'}, NOW)
                return 'Fiat'
            except ValueError:
                return 'Jeep'

        with ThreadPoolExecutor(2) as pool:
            corrected, _ = pool.submit(correct), pool.submit(parking.park, 'owner', draft).result()
            said = corrected.result()
        assert parking.take('owner', draft.id).fields['marka'] == said


def test_expired_customer_data_disappears_without_another_call(monkeypatch):
    monkeypatch.setattr(intake_draft, 'TTL_SECONDS', -0.9)  # the timer fires after at least one second
    parking, draft = Parking(), Draft()
    draft.update({'klient': 'Jan Testowy'}, NOW)
    parking.park('owner', draft)
    assert parking.drafts and parking.timer.daemon
    parking.timer.join(5)
    assert parking.drafts == {} and parking.timer is None


def test_only_the_newest_drafts_are_kept():
    parking, drafts = Parking(), [Draft() for _ in range(intake_draft.MAX_PARKED + 2)]
    for draft in drafts:
        draft.update({'marka': 'Jeep'}, NOW)
        parking.park('owner', draft)
    assert [row['id'] for row in parking.waiting('owner')] == [d.id for d in drafts[2:]]


def test_the_draft_is_not_offered_to_the_model_before_it_can_be_saved():
    names = {tool['name'] for tool in live_voice.TOOLS[0]['functionDeclarations']}
    assert not any('przyj' in name or 'szkic' in name for name in names)
