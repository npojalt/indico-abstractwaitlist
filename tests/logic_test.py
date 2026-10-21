# This file is part of the Abstract Waiting List plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Abstract Waiting List plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

import pytest

from indico.modules.events.abstracts.models.abstracts import Abstract, AbstractState
from indico.modules.events.abstracts.models.reviews import AbstractAction
from indico.modules.events.abstracts.operations import judge_abstract, reset_abstract_state, withdraw_abstract
from indico.modules.events.contributions.operations import delete_contribution
from indico.modules.events.features.util import set_feature_enabled
from indico.modules.events.models.events import EventType
from indico.modules.events.tracks.models.tracks import Track

from indico_abstractwaitlist import contract
from indico_abstractwaitlist.logic import WaitlistError, add_entry, entries, move, open_spots, promote, remove_entry
from indico_abstractwaitlist.models.waitlist import OpeningReason, SpotOpening


pytestmark = pytest.mark.usefixtures('request_context')


@pytest.fixture(autouse=True)
def notified(monkeypatch):
    """The openings the conveners would have been emailed about."""
    sent = []
    monkeypatch.setattr('indico_abstractwaitlist.notifications.notify_opening', sent.append)
    return sent


@pytest.fixture
def track(db, dummy_event):
    dummy_event.type_ = EventType.conference
    set_feature_enabled(dummy_event, 'abstracts', True)
    set_feature_enabled(dummy_event, 'abstractwaitlist', True)
    track = Track(event=dummy_event, title='Pedagogy')
    db.session.add(track)
    db.session.flush()
    return track


@pytest.fixture
def make_abstract(db, dummy_event, dummy_user, track):
    counter = iter(range(1, 1000))

    def _make():
        n = next(counter)
        abstract = Abstract(event=dummy_event, title=f'Abstract {n}', friendly_id=n, submitter=dummy_user)
        abstract.submitted_for_tracks = abstract.reviewed_for_tracks = {track}
        db.session.add(abstract)
        db.session.flush()
        return abstract
    return _make


def _ids(track):
    return [e.abstract.friendly_id for e in entries(track)]


def _accept(abstract, track, judge, db):
    judge_abstract(abstract, {'judgment_comment': '', 'accepted_track': track}, AbstractAction.accept, judge)
    db.session.flush()


def test_add_at_end_and_at_rank(make_abstract, track, dummy_user):
    a, b, c = make_abstract(), make_abstract(), make_abstract()
    add_entry(a, track, dummy_user)
    add_entry(b, track, dummy_user)
    add_entry(c, track, dummy_user, rank=1)
    assert _ids(track) == [3, 1, 2]
    assert [e.rank for e in entries(track)] == [1, 2, 3]


def test_cannot_list_twice_or_decided(make_abstract, track, dummy_user, db):
    a = make_abstract()
    add_entry(a, track, dummy_user)
    with pytest.raises(WaitlistError):
        add_entry(a, track, dummy_user)
    b = make_abstract()
    _accept(b, track, dummy_user, db)
    with pytest.raises(WaitlistError):
        add_entry(b, track, dummy_user)


def test_moves(make_abstract, track, dummy_user):
    for __ in range(4):
        add_entry(make_abstract(), track, dummy_user)
    first, __, __, fourth = entries(track)
    move(fourth, direction='top')
    assert _ids(track) == [4, 1, 2, 3]
    move(fourth, direction='down')
    assert _ids(track) == [1, 4, 2, 3]
    move(first, rank=99)
    assert _ids(track) == [4, 2, 3, 1]
    assert [e.rank for e in entries(track)] == [1, 2, 3, 4]


def test_remove_compacts(make_abstract, track, dummy_user):
    for __ in range(3):
        add_entry(make_abstract(), track, dummy_user)
    remove_entry(entries(track)[0], dummy_user)
    assert [e.rank for e in entries(track)] == [1, 2]


def test_core_decision_takes_an_abstract_off_the_list(make_abstract, track, dummy_user, db):
    a, b = make_abstract(), make_abstract()
    add_entry(a, track, dummy_user)
    add_entry(b, track, dummy_user)
    judge_abstract(a, {'judgment_comment': ''}, AbstractAction.reject, dummy_user)
    db.session.flush()
    assert _ids(track) == [2]


def test_promote_accepts_in_the_track_and_fills_the_oldest_opening(make_abstract, track, dummy_user, db):
    leaving, reserve = make_abstract(), make_abstract()
    _accept(leaving, track, dummy_user, db)
    add_entry(reserve, track, dummy_user)
    withdraw_abstract(leaving)
    db.session.flush()
    [opening] = open_spots(track)
    assert opening.reason == OpeningReason.withdrawn
    assert opening.left_abstract == leaving
    promote(entries(track)[0], dummy_user)
    assert reserve.state == AbstractState.accepted
    assert reserve.accepted_track == track
    assert reserve.contribution is not None
    assert entries(track) == []
    assert opening.promoted_abstract == reserve
    assert open_spots(track) == []


def test_reset_of_an_acceptance_opens_a_place(make_abstract, track, dummy_user, db):
    a = make_abstract()
    _accept(a, track, dummy_user, db)
    reset_abstract_state(a)
    db.session.flush()
    assert [o.reason for o in open_spots(track)] == [OpeningReason.reset]


def test_deleting_the_contribution_opens_a_place(make_abstract, track, dummy_user, db):
    a = make_abstract()
    _accept(a, track, dummy_user, db)
    delete_contribution(a.contribution)
    db.session.flush()
    assert [o.reason for o in open_spots(track)] == [OpeningReason.contribution_deleted]
    assert a.state == AbstractState.accepted


def test_withdrawing_an_accepted_abstract_is_counted_once(make_abstract, track, dummy_user, db, notified):
    # Withdrawal deletes the contribution as well; that must not record a
    # second opening, nor email the conveners twice.
    a = make_abstract()
    _accept(a, track, dummy_user, db)
    withdraw_abstract(a)
    db.session.flush()
    assert len(SpotOpening.query.all()) == 1
    assert len(notified) == 1


def test_withdrawing_an_undecided_abstract_opens_nothing(make_abstract, track, dummy_user, db, notified):
    a = make_abstract()
    add_entry(a, track, dummy_user)
    withdraw_abstract(a)
    db.session.flush()
    assert open_spots(track) == []
    assert notified == []
    assert entries(track) == []


def test_contract_reports_the_rank(make_abstract, track, dummy_user):
    a, b = make_abstract(), make_abstract()
    add_entry(a, track, dummy_user)
    add_entry(b, track, dummy_user)
    assert contract.first_value(contract.waitlist_rank, b) == ('Pedagogy', 2)
    assert contract.first_value(contract.waitlist_rank, make_abstract()) is None


def test_detection_works_when_the_state_was_expired(make_abstract, track, dummy_user, db):
    # After a commit every attribute is expired; judging then must neither
    # autoflush a half-judged row (a check constraint forbids it) nor miss
    # that the abstract had been accepted.
    a = make_abstract()
    _accept(a, track, dummy_user, db)
    db.session.expire(a)
    reset_abstract_state(a)
    db.session.flush()
    assert [o.reason for o in open_spots(track)] == [OpeningReason.reset]
