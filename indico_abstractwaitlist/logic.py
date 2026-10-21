# This file is part of the Abstract Waiting List plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Abstract Waiting List plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

"""Ranking, promotion, and noticing when a place opens."""

from indico.core.db import db
from indico.modules.events.abstracts.models.abstracts import AbstractState
from indico.modules.events.abstracts.models.reviews import AbstractAction
from indico.modules.events.abstracts.notifications import send_abstract_notifications
from indico.modules.events.abstracts.operations import judge_abstract
from indico.modules.logs.models.entries import EventLogRealm, LogKind
from indico.util.date_time import now_utc

from indico_abstractwaitlist import _
from indico_abstractwaitlist.models.waitlist import OpeningReason, SpotOpening, WaitlistEntry


class WaitlistError(ValueError):
    """Something the rules do not allow."""


def entries(track):
    return WaitlistEntry.query.filter_by(track_id=track.id).order_by(WaitlistEntry.rank, WaitlistEntry.id).all()


def _write_ranks(ordered):
    # Two passes, because ranks are rewritten in place and an intermediate
    # state may briefly hold the same rank twice; nothing enforces uniqueness
    # in the database for that reason, and the order is what matters.
    for rank, entry in enumerate(ordered, 1):
        entry.rank = rank
    db.session.flush()


def compact(track):
    """Renumber a track's list 1, 2, 3, ... keeping its order."""
    _write_ranks(entries(track))


def add_entry(abstract, track, user, rank=None, note=''):
    """Put an abstract on a track's waiting list, at `rank` (1-based) or at the end."""
    if abstract.state != AbstractState.submitted or abstract.is_deleted:
        raise WaitlistError(_('Only an abstract still awaiting a decision can be waitlisted.'))
    if track not in abstract.reviewed_for_tracks and track not in abstract.submitted_for_tracks:
        raise WaitlistError(_('The abstract is not in the track "{}".').format(track.title))
    if abstract.abstractwaitlist_entry is not None:
        raise WaitlistError(_('Abstract #{} is already on a waiting list.').format(abstract.friendly_id))
    current = entries(track)
    position = len(current) if not rank else max(0, min(rank - 1, len(current)))
    entry = WaitlistEntry(event_id=abstract.event_id, abstract=abstract, track=track, added_by=user,
                          note=note or '', rank=position + 1)
    db.session.add(entry)
    current.insert(position, entry)
    _write_ranks(current)
    abstract.log(EventLogRealm.reviewing, LogKind.change, 'Waiting list',
                 f'{abstract.verbose_title} added to the waiting list', user,
                 data={'Track': track.title, 'Rank': entry.rank})
    return entry


def move(entry, direction=None, rank=None):
    """Move an entry one step, to either end, or to a given rank."""
    current = entries(entry.track)
    index = current.index(entry)
    current.pop(index)
    if rank is not None:
        target = max(0, min(rank - 1, len(current)))
    elif direction == 'up':
        target = max(0, index - 1)
    elif direction == 'down':
        target = min(len(current), index + 1)
    elif direction == 'top':
        target = 0
    elif direction == 'bottom':
        target = len(current)
    else:
        raise ValueError(direction)
    current.insert(target, entry)
    _write_ranks(current)


def remove_entry(entry, user=None):
    track = entry.track
    abstract = entry.abstract
    db.session.delete(entry)
    db.session.flush()
    db.session.expire(abstract, ['abstractwaitlist_entry'])
    compact(track)
    if user is not None:
        abstract.log(EventLogRealm.reviewing, LogKind.change, 'Waiting list',
                     f'{abstract.verbose_title} removed from the waiting list', user)


def open_spots(track):
    return (SpotOpening.query
            .filter_by(track_id=track.id, resolved_dt=None)
            .order_by(SpotOpening.detected_dt, SpotOpening.id)
            .all())


def promote(entry, judge, opening=None, comment=''):
    """Accept a waitlisted abstract in its track through core's judgment and notifications.

    Fills `opening`, or else the track's oldest open spot if there is one.

    :return: whether core sent an acceptance email -- it only does if the
             event has an abstract notification that matches.
    """
    abstract = entry.abstract
    track = entry.track
    if abstract.state != AbstractState.submitted:
        raise WaitlistError(_('Abstract #{} has already been decided.').format(abstract.friendly_id))
    judge_abstract(abstract, {'judgment_comment': comment, 'accepted_track': track}, AbstractAction.accept, judge)
    email_sent = send_abstract_notifications(abstract)
    # The state listener has taken the entry off the list already (an
    # abstract that leaves `submitted` always leaves the list); make sure,
    # then close the gap.
    if inspect_entry_alive(entry):
        db.session.delete(entry)
    db.session.flush()
    compact(track)
    if opening is None:
        spots = open_spots(track)
        opening = spots[0] if spots else None
    if opening is not None:
        opening.promoted_abstract = abstract
        opening.resolved_by = judge
        opening.resolved_dt = now_utc()
    abstract.log(EventLogRealm.reviewing, LogKind.positive, 'Waiting list',
                 f'{abstract.verbose_title} promoted from the waiting list', judge,
                 data={'Track': track.title, 'Notifications sent': email_sent})
    db.session.flush()
    return email_sent


def inspect_entry_alive(entry):
    from sqlalchemy import inspect
    state = inspect(entry)
    return state.persistent and not state.deleted and entry not in db.session.deleted


def dismiss(opening, user):
    opening.is_dismissed = True
    opening.resolved_by = user
    opening.resolved_dt = now_utc()
    db.session.flush()


def record_opening(event, track, reason, left_abstract=None):
    opening = SpotOpening(event_id=event.id, track=track, reason=reason, left_abstract=left_abstract)
    db.session.add(opening)
    return opening


def reason_for_state_change(new_state):
    if new_state == AbstractState.withdrawn:
        return OpeningReason.withdrawn
    if new_state == AbstractState.submitted:
        return OpeningReason.reset
    return OpeningReason.other


#: Key in `db.session.info` for openings recorded since the last flush, whose
#: conveners have not been told yet.
PENDING_KEY = 'abstractwaitlist_pending_openings'


def on_state_change(abstract, new_state, old_state):
    """React to core changing an abstract's state. Runs inside an attribute listener: no flushing.

    An accepted abstract leaving `accepted` records an opening. Core's
    withdrawal goes accepted -> submitted -> withdrawn in one call (it resets
    the judgment first), so the second step upgrades the opening the first
    one recorded instead of adding another. The conveners are told at flush
    time, once the reason is final -- see `flush_pending`.
    """
    if new_state != AbstractState.submitted:
        entry = abstract.abstractwaitlist_entry
        if entry is not None and inspect_entry_alive(entry):
            db.session.delete(entry)
    pending = db.session.info.setdefault(PENDING_KEY, [])
    if old_state == AbstractState.accepted and new_state != AbstractState.accepted:
        pending.append(record_opening(abstract.event, abstract.accepted_track, reason_for_state_change(new_state),
                                      left_abstract=abstract))
    elif old_state == AbstractState.submitted:
        for opening in pending:
            if opening.left_abstract is abstract and opening.reason == OpeningReason.reset:
                opening.reason = reason_for_state_change(new_state)


def flush_pending(notify):
    """Hand each opening recorded since the last flush to `notify`, once."""
    pending = db.session.info.pop(PENDING_KEY, [])
    for opening in pending:
        notify(opening)
