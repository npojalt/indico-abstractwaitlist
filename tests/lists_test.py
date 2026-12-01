# This file is part of the Abstract Waiting List plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Abstract Waiting List plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

import pytest

from indico.modules.events.abstracts.models.abstracts import Abstract, AbstractState
from indico.modules.events.abstracts.models.reviews import AbstractAction, AbstractReview
from indico.modules.events.abstracts.operations import judge_abstract, withdraw_abstract
from indico.modules.events.contributions.models.types import ContributionType
from indico.modules.events.features.util import set_feature_enabled
from indico.modules.events.models.events import EventType
from indico.modules.events.tracks.models.tracks import Track

from indico_abstractwaitlist import contract
from indico_abstractwaitlist.logic import (WaitlistError, add_entry, all_lists, entries, is_ready, open_spots, promote,
                                           suggested_contrib_type)
from indico_abstractwaitlist.plugin import AbstractWaitlistPlugin


pytestmark = pytest.mark.usefixtures('request_context')


@pytest.fixture(autouse=True)
def notified(monkeypatch):
    sent = []
    monkeypatch.setattr('indico_abstractwaitlist.notifications.notify_opening', sent.append)
    return sent


@pytest.fixture
def setup(db, dummy_event):
    dummy_event.type_ = EventType.conference
    set_feature_enabled(dummy_event, 'abstracts', True)
    set_feature_enabled(dummy_event, 'abstractwaitlist', True)
    track = Track(event=dummy_event, title='Pedagogy')
    talk = ContributionType(event=dummy_event, name='Talk')
    poster = ContributionType(event=dummy_event, name='Poster')
    db.session.add_all([track, talk, poster])
    db.session.flush()
    AbstractWaitlistPlugin.event_settings.set(dummy_event, 'list_types', [poster.id])
    return track, talk, poster


@pytest.fixture
def make_abstract(db, dummy_event, dummy_user):
    counter = iter(range(1, 1000))

    def _make(track, contrib_type=None):
        n = next(counter)
        abstract = Abstract(event=dummy_event, title=f'Abstract {n}', friendly_id=n, submitter=dummy_user,
                            submitted_contrib_type=contrib_type)
        abstract.submitted_for_tracks = abstract.reviewed_for_tracks = {track}
        db.session.add(abstract)
        db.session.flush()
        return abstract
    return _make


def test_types_with_their_own_list_are_kept_apart(setup, make_abstract, dummy_user):
    track, talk, poster = setup
    t1, t2, p1 = make_abstract(track, talk), make_abstract(track, talk), make_abstract(track, poster)
    add_entry(t1, track, dummy_user)
    add_entry(p1, track, dummy_user, contrib_type=poster)
    add_entry(t2, track, dummy_user, contrib_type=talk)  # Talk has no list of its own: main list
    assert [(ct, [e.abstract for e in items]) for ct, items in all_lists(track)] == [(None, [t1, t2]),
                                                                                   (poster, [p1])]
    assert [e.rank for e in entries(track, poster)] == [1]
    assert contract.first_value(contract.waitlist_rank, p1) == ('Pedagogy, Poster list', 1)
    assert contract.first_value(contract.waitlist_rank, t2) == ('Pedagogy', 2)


def test_a_withdrawn_poster_opens_a_place_on_the_poster_list(setup, make_abstract, dummy_user, db):
    track, talk, poster = setup
    accepted = make_abstract(track, poster)
    judge_abstract(accepted, {'judgment_comment': '', 'accepted_track': track}, AbstractAction.accept, dummy_user)
    db.session.flush()
    waiting_talk, waiting_poster = make_abstract(track, talk), make_abstract(track, poster)
    add_entry(waiting_talk, track, dummy_user)
    add_entry(waiting_poster, track, dummy_user, contrib_type=poster)
    withdraw_abstract(accepted)
    db.session.flush()
    assert open_spots(track, None) == []
    [opening] = open_spots(track, poster)
    # Promoting the poster fills the poster place, as a poster.
    promote(entries(track, poster)[0], dummy_user)
    assert opening.promoted_abstract == waiting_poster
    assert waiting_poster.accepted_contrib_type == poster
    assert waiting_talk.state == AbstractState.submitted


def test_promote_can_change_the_contribution_type(setup, make_abstract, dummy_user):
    track, talk, poster = setup
    abstract = make_abstract(track, talk)
    entry = add_entry(abstract, track, dummy_user)
    promote(entry, dummy_user, contrib_type=poster)
    assert abstract.accepted_contrib_type == poster


def test_suggested_type_follows_the_list_then_the_reviewers(setup, make_abstract, dummy_user, create_user):
    track, talk, poster = setup
    abstract = make_abstract(track, talk)
    entry = add_entry(abstract, track, dummy_user)
    assert suggested_contrib_type(entry) == talk
    for i in range(2):
        abstract.reviews.append(AbstractReview(user=create_user(500 + i, email=f'r{i}@example.com'), track=track,
                                               proposed_action=AbstractAction.accept,
                                               proposed_contribution_type=poster))
    assert suggested_contrib_type(entry) == poster
    on_list = add_entry(make_abstract(track, talk), track, dummy_user, contrib_type=poster)
    assert suggested_contrib_type(on_list) == poster


def test_ready_only_promotion_waits_for_complete_reviews(setup, make_abstract, dummy_user):
    track, __, __ = setup
    abstract = make_abstract(track)
    entry = add_entry(abstract, track, dummy_user)
    assert is_ready(abstract) is None  # nobody to ask
    status = {'ready': False}

    def _status(sender, **kwargs):
        return status

    contract.review_status.connect(_status)
    try:
        assert is_ready(abstract) is False
        promote_ready_only = AbstractWaitlistPlugin.event_settings
        promote_ready_only.set(track.event, 'promote_ready_only', True)
        with pytest.raises(WaitlistError):
            promote(entry, dummy_user)
        status['ready'] = True
        promote(entry, dummy_user)
    finally:
        contract.review_status.disconnect(_status)
    assert abstract.state == AbstractState.accepted
