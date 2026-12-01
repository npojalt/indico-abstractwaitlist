# This file is part of the Abstract Waiting List plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Abstract Waiting List plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

from indico.core.db import db
from indico.core.db.sqlalchemy import PyIntEnum, UTCDateTime
from indico.util.date_time import now_utc
from indico.util.enum import RichIntEnum
from indico.util.string import format_repr

from indico_abstractwaitlist import _


class OpeningReason(RichIntEnum):
    __titles__ = [None, _('Accepted abstract withdrawn'), _('Acceptance reset'), _('Contribution deleted'),
                  _('Reported by hand'), _('Decision changed')]
    withdrawn = 1
    reset = 2
    contribution_deleted = 3
    manual = 4
    other = 5


class WaitlistEntry(db.Model):
    """A reserve abstract, ranked within its track. Its core state stays `submitted` while listed."""

    __tablename__ = 'entries'
    __table_args__ = (db.CheckConstraint('rank > 0', 'positive_rank'),
                      {'schema': 'plugin_abstractwaitlist'})

    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey('events.events.id'), nullable=False, index=True)
    abstract_id = db.Column(db.Integer, db.ForeignKey('event_abstracts.abstracts.id'), nullable=False, unique=True)
    track_id = db.Column(db.Integer, db.ForeignKey('events.tracks.id'), nullable=False, index=True)
    #: The contribution type with its own list (e.g. Poster), or None for the track's main list.
    contrib_type_id = db.Column(db.Integer, db.ForeignKey('events.contribution_types.id'), nullable=True,
                                index=True)
    rank = db.Column(db.Integer, nullable=False)
    added_by_id = db.Column(db.Integer, db.ForeignKey('users.users.id'), nullable=True)
    added_dt = db.Column(UTCDateTime, nullable=False, default=now_utc)
    note = db.Column(db.Text, nullable=False, default='')

    abstract = db.relationship('Abstract', lazy=True,
                               backref=db.backref('abstractwaitlist_entry', uselist=False, lazy=True))
    track = db.relationship('Track', lazy=True)
    contrib_type = db.relationship('ContributionType', lazy=True)
    added_by = db.relationship('User', lazy=True)

    def __repr__(self):
        return format_repr(self, 'id', 'abstract_id', 'track_id', 'rank')


class SpotOpening(db.Model):
    """A place freed in a track, waiting for the conveners to fill it from the list -- or dismiss it."""

    __tablename__ = 'openings'
    __table_args__ = {'schema': 'plugin_abstractwaitlist'}

    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey('events.events.id'), nullable=False, index=True)
    #: None when the abstract that left had been accepted without a track.
    track_id = db.Column(db.Integer, db.ForeignKey('events.tracks.id'), nullable=True, index=True)
    #: The list the place belongs to: a contribution type with its own list, or None for the main list.
    contrib_type_id = db.Column(db.Integer, db.ForeignKey('events.contribution_types.id'), nullable=True)
    #: The abstract whose place opened, if known.
    left_abstract_id = db.Column(db.Integer, db.ForeignKey('event_abstracts.abstracts.id'), nullable=True)
    reason = db.Column(PyIntEnum(OpeningReason), nullable=False)
    detected_dt = db.Column(UTCDateTime, nullable=False, default=now_utc)
    #: The waitlisted abstract promoted into this place.
    promoted_abstract_id = db.Column(db.Integer, db.ForeignKey('event_abstracts.abstracts.id'), nullable=True)
    resolved_by_id = db.Column(db.Integer, db.ForeignKey('users.users.id'), nullable=True)
    resolved_dt = db.Column(UTCDateTime, nullable=True)
    is_dismissed = db.Column(db.Boolean, nullable=False, default=False)

    track = db.relationship('Track', lazy=True)
    contrib_type = db.relationship('ContributionType', lazy=True)
    left_abstract = db.relationship('Abstract', lazy=True, foreign_keys=left_abstract_id)
    promoted_abstract = db.relationship('Abstract', lazy=True, foreign_keys=promoted_abstract_id)
    resolved_by = db.relationship('User', lazy=True)

    @property
    def is_open(self):
        return self.resolved_dt is None

    def __repr__(self):
        return format_repr(self, 'id', 'track_id', 'left_abstract_id', reason=None)
