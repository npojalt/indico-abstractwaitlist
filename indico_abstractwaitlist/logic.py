# This file is part of the Abstract Waiting List plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Abstract Waiting List plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

"""Ranking, promotion, and noticing when a place opens."""

from collections import Counter

from indico.core.db import db
from indico.modules.events.abstracts.models.abstracts import AbstractState
from indico.modules.events.abstracts.models.reviews import AbstractAction
from indico.modules.events.abstracts.notifications import send_abstract_notifications
from indico.modules.events.abstracts.operations import judge_abstract
from indico.modules.logs.models.entries import EventLogRealm, LogKind
from indico.util.date_time import now_utc

from indico_abstractwaitlist import _, contract
from indico_abstractwaitlist.models.waitlist import OpeningReason, SpotOpening, WaitlistEntry


class WaitlistError(ValueError):
    """Something the rules do not allow."""


def _settings():
    from indico_abstractwaitlist.plugin import AbstractWaitlistPlugin
    return AbstractWaitlistPlugin.event_settings


def list_types(event):
    """The contribution types that have a waiting list of their own, in the event's order."""
    ids = set(_settings().get(event, 'list_types'))
    return [ct for ct in event.contribution_types.order_by('name') if ct.id in ids]


def list_for(event, contrib_type):
    """The list an abstract or place of this contribution type belongs to: the type, or None for the main list."""
    return contrib_type if contrib_type is not None and contrib_type in list_types(event) else None


def entries(track, contrib_type=None):
    """One list of a track, in rank order: the main list, or a contribution type's own list."""
    return (WaitlistEntry.query
            .filter_by(track_id=track.id, contrib_type_id=contrib_type.id if contrib_type else None)
            .order_by(WaitlistEntry.rank, WaitlistEntry.id)
            .all())


def all_lists(track):
    """``[(contrib type or None, entries)]``: the main list first, then each type's own list."""
    return [(ct, entries(track, ct)) for ct in (None, *list_types(track.event))]


def _write_ranks(ordered):
    # Two passes, because ranks are rewritten in place and an intermediate
    # state may briefly hold the same rank twice; nothing enforces uniqueness
    # in the database for that reason, and the order is what matters.
    for rank, entry in enumerate(ordered, 1):
        entry.rank = rank
    db.session.flush()


def compact(track, contrib_type=None):
    """Renumber one of a track's lists 1, 2, 3, ... keeping its order."""
    _write_ranks(entries(track, contrib_type))


def add_entry(abstract, track, user, rank=None, note='', contrib_type=None):
    """Put an abstract on one of a track's waiting lists, at `rank` (1-based) or at the end.

    :param contrib_type: the contribution type whose own list it goes on, or
                         None for the main list.
    """
    if abstract.state != AbstractState.submitted or abstract.is_deleted:
        raise WaitlistError(_('Only an abstract still awaiting a decision can be waitlisted.'))
    if track not in abstract.reviewed_for_tracks and track not in abstract.submitted_for_tracks:
        raise WaitlistError(_('The abstract is not in the track "{}".').format(track.title))
    if abstract.abstractwaitlist_entry is not None:
        raise WaitlistError(_('Abstract #{} is already on a waiting list.').format(abstract.friendly_id))
    contrib_type = list_for(abstract.event, contrib_type)
    current = entries(track, contrib_type)
    position = len(current) if not rank else max(0, min(rank - 1, len(current)))
    entry = WaitlistEntry(event_id=abstract.event_id, abstract=abstract, track=track, contrib_type=contrib_type,
                          added_by=user, note=note or '', rank=position + 1)
    db.session.add(entry)
    current.insert(position, entry)
    _write_ranks(current)
    abstract.log(EventLogRealm.reviewing, LogKind.change, 'Waiting list',
                 f'{abstract.verbose_title} added to the waiting list', user,
                 data={'Track': track.title, 'List': contrib_type.name if contrib_type else 'Main', 'Rank': entry.rank})
    return entry


def move(entry, direction=None, rank=None):
    """Move an entry one step, to either end, or to a given rank, within its list."""
    current = entries(entry.track, entry.contrib_type)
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
    contrib_type = entry.contrib_type
    abstract = entry.abstract
    db.session.delete(entry)
    db.session.flush()
    db.session.expire(abstract, ['abstractwaitlist_entry'])
    compact(track, contrib_type)
    if user is not None:
        abstract.log(EventLogRealm.reviewing, LogKind.change, 'Waiting list',
                     f'{abstract.verbose_title} removed from the waiting list', user)


def open_spots(track, contrib_type=False):
    """A track's open places, oldest first: all of them, or (given a type or None) one list's."""
    query = SpotOpening.query.filter_by(track_id=track.id, resolved_dt=None)
    if contrib_type is not False:
        query = query.filter_by(contrib_type_id=contrib_type.id if contrib_type else None)
    return query.order_by(SpotOpening.detected_dt, SpotOpening.id).all()


def review_status(abstract):
    """What Review Assignment says about the abstract's reviews, or None without it."""
    return contract.first_value(contract.review_status, abstract)


def is_ready(abstract):
    """Whether the abstract's reviews are all in and current. None when nobody can tell."""
    status = review_status(abstract)
    return None if status is None else status['ready']


def suggested_contrib_type(entry):
    """The contribution type to accept a promoted abstract as.

    Its own list's type; else the type most of its reviewers proposed; else
    the type the authors submitted it as.
    """
    if entry.contrib_type is not None:
        return entry.contrib_type
    abstract = entry.abstract
    proposed = Counter(r.proposed_contribution_type for r in abstract.reviews if r.proposed_contribution_type)
    if proposed:
        return max(proposed.items(), key=lambda kv: (kv[1], -kv[0].id))[0]
    return abstract.submitted_contrib_type


def promote(entry, judge, opening=None, comment='', contrib_type=None):
    """Accept a waitlisted abstract in its track through core's judgment and notifications.

    Fills `opening`, or else the oldest open place in the entry's own list,
    if there is one. Accepts it as `contrib_type`, or as the type it was
    submitted as.

    :return: whether core sent an acceptance email -- it only does if the
             event has an abstract notification that matches.
    """
    abstract = entry.abstract
    track = entry.track
    own_list = entry.contrib_type
    if abstract.state != AbstractState.submitted:
        raise WaitlistError(_('Abstract #{} has already been decided.').format(abstract.friendly_id))
    if _settings().get(abstract.event, 'promote_ready_only') and is_ready(abstract) is False:
        raise WaitlistError(_('Abstract #{} still has reviews outstanding or written before its latest '
                              'revision.').format(abstract.friendly_id))
    data = {'judgment_comment': comment, 'accepted_track': track}
    if contrib_type is not None:
        data['accepted_contrib_type'] = contrib_type
    judge_abstract(abstract, data, AbstractAction.accept, judge)
    email_sent = send_abstract_notifications(abstract)
    # The state listener has taken the entry off the list already (an
    # abstract that leaves `submitted` always leaves the list); make sure,
    # then close the gap.
    if inspect_entry_alive(entry):
        db.session.delete(entry)
    db.session.flush()
    compact(track, own_list)
    if opening is None:
        spots = open_spots(track, own_list)
        opening = spots[0] if spots else None
    if opening is not None:
        opening.promoted_abstract = abstract
        opening.resolved_by = judge
        opening.resolved_dt = now_utc()
    abstract.log(EventLogRealm.reviewing, LogKind.positive, 'Waiting list',
                 f'{abstract.verbose_title} promoted from the waiting list', judge,
                 data={'Track': track.title, 'Type': abstract.accepted_contrib_type.name
                       if abstract.accepted_contrib_type else None, 'Notifications sent': email_sent})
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


def record_opening(event, track, reason, left_abstract=None, contrib_type=None):
    """Note a place that opened. It belongs to the departing abstract's type's list, if that type has one."""
    if left_abstract is not None and contrib_type is None:
        contrib_type = left_abstract.accepted_contrib_type
    opening = SpotOpening(event_id=event.id, track=track, reason=reason, left_abstract=left_abstract,
                          contrib_type=list_for(event, contrib_type))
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
