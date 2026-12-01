# This file is part of the Abstract Waiting List plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Abstract Waiting List plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

from flask import session
from sqlalchemy import event as sa_event
from sqlalchemy.orm.attributes import NEVER_SET, NO_VALUE

from indico.core import signals
from indico.core.db import db
from indico.core.plugins import IndicoPlugin, url_for_plugin
from indico.modules.events.abstracts.models.abstracts import Abstract, AbstractState
from indico.modules.events.features.base import EventFeature
from indico.modules.events.layout.util import MenuEntryData
from indico.web.menu import SideMenuItem

from indico_abstractwaitlist import _, contract
from indico_abstractwaitlist.blueprint import blueprint


#: The event feature this plugin is gated behind. Also used by `blueprint.py`.
FEATURE_NAME = 'abstractwaitlist'

DEFAULT_AUTHOR_MESSAGE = _(
    'Thank you for your proposal. The committee would like to include it, but the programme is full, so it has '
    'been placed on the waiting list for its track. If a place opens up we will contact you straight away.'
)

_state_listener_installed = False


def _on_state_set(abstract, value, oldvalue, initiator):
    # Core signals only withdrawals, so judgments and resets are caught here.
    # This runs while core is half-way through changing the row (e.g. the
    # judge set but not yet the state, which a check constraint forbids), so
    # nothing in here may trigger an autoflush.
    if value == oldvalue:
        return
    with db.session.no_autoflush:
        if abstract.id is None or abstract.event is None or not abstract.event.has_feature(FEATURE_NAME):
            return
        if oldvalue in (NO_VALUE, NEVER_SET):
            # Not loaded (e.g. expired by a commit). The database still has the
            # old value; `active_history` would fetch it too, but through a
            # query that autoflushes first.
            oldvalue = db.session.query(Abstract.state).filter(Abstract.id == abstract.id).scalar()
            if value == oldvalue:
                return
        from indico_abstractwaitlist.logic import on_state_change
        on_state_change(abstract, value, oldvalue)


def _before_flush(session, flush_context, instances):
    from indico_abstractwaitlist.logic import PENDING_KEY, flush_pending
    if not session.info.get(PENDING_KEY):
        return

    def _notify(opening):
        event = opening.left_abstract.event
        if AbstractWaitlistPlugin.event_settings.get(event, 'notify_on_opening'):
            from indico_abstractwaitlist import notifications
            notifications.notify_opening(opening)

    with session.no_autoflush:
        flush_pending(_notify)


class AbstractWaitlistPlugin(IndicoPlugin):
    """Abstract Waiting List

    Keeps a ranked reserve of abstracts per track, notices when an accepted
    presenter's place opens -- withdrawal, a deleted contribution, a changed
    decision -- and promotes the next abstract with one click through core's
    own acceptance.
    """

    configurable = False

    default_event_settings = {
        'notify_on_opening': True,
        'author_message': '',
        #: Ids of the contribution types with a waiting list of their own.
        'list_types': [],
        'promote_ready_only': False,
    }

    def init(self):
        global _state_listener_installed  # ruff: ignore[global-statement]
        super().init()
        self.connect(signals.event.get_feature_definitions, self._get_feature_definitions)
        self.connect(signals.menu.items, self._add_management_sidemenu_item, sender='event-management-sidemenu')
        self.connect(signals.event.sidemenu, self._add_display_sidemenu_items)
        self.connect(signals.event.contribution_deleted, self._contribution_deleted)
        self.connect(signals.event.abstract_deleted, self._abstract_deleted)
        self.connect(contract.waitlist_rank, self._waitlist_rank)
        if not _state_listener_installed:
            sa_event.listen(Abstract.state, 'set', _on_state_set)
            sa_event.listen(db.session, 'before_flush', _before_flush)
            _state_listener_installed = True

    def get_blueprints(self):
        return blueprint

    def _get_feature_definitions(self, sender, **kwargs):
        return AbstractWaitlistFeature

    def _add_management_sidemenu_item(self, sender, event, **kwargs):
        if not event.has_feature(FEATURE_NAME) or not event.can_manage(session.user, permission='abstracts'):
            return
        return SideMenuItem('abstractwaitlist', _('Waiting list'), url_for_plugin('abstractwaitlist.settings', event),
                            section='workflows', weight=17)

    def _add_display_sidemenu_items(self, sender, **kwargs):
        from indico_abstractwaitlist.access import viewable_tracks

        yield MenuEntryData(title=_('Waiting list'), name='waitlist', endpoint='abstractwaitlist.index', position=8,
                            visible=lambda event: (event.has_feature(FEATURE_NAME)
                                                   and bool(viewable_tracks(event, session.user))))

    def _contribution_deleted(self, contrib, **kwargs):
        # Deleting the contribution of an accepted abstract frees its place
        # while leaving the abstract itself accepted. (Withdrawing the
        # abstract deletes its contribution too, but unlinks it first, so that
        # path is the state listener's and is not counted twice.)
        if contrib.abstract_id is None or not contrib.event.has_feature(FEATURE_NAME):
            return
        abstract = Abstract.get(contrib.abstract_id)
        if abstract is None or abstract.state != AbstractState.accepted:
            return
        from indico_abstractwaitlist.logic import record_opening
        from indico_abstractwaitlist.models.waitlist import OpeningReason
        opening = record_opening(abstract.event, abstract.accepted_track or contrib.track,
                                 OpeningReason.contribution_deleted, left_abstract=abstract)
        db.session.flush()
        if self.event_settings.get(abstract.event, 'notify_on_opening'):
            from indico_abstractwaitlist import notifications
            notifications.notify_opening(opening)

    def _abstract_deleted(self, abstract, **kwargs):
        entry = abstract.abstractwaitlist_entry
        if entry is not None:
            from indico_abstractwaitlist.logic import remove_entry
            remove_entry(entry)

    def _waitlist_rank(self, abstract, **kwargs):
        if not abstract.event.has_feature(FEATURE_NAME):
            return None
        entry = abstract.abstractwaitlist_entry
        if entry is None:
            return None
        from indico_abstractwaitlist.logic import entries
        place = entry.track.title
        if entry.contrib_type is not None:
            place = _('{track}, {type} list').format(track=place, type=entry.contrib_type.name)
        return place, entries(entry.track, entry.contrib_type).index(entry) + 1


class AbstractWaitlistFeature(EventFeature):
    name = FEATURE_NAME
    friendly_name = _('Abstract waiting list')
    requires = {'abstracts'}
    description = _('Keep a ranked reserve of abstracts per track and promote the next one with one click when an '
                    'accepted presenter withdraws.')

    @classmethod
    def is_allowed_for_event(cls, event):
        return event.type == 'conference'
