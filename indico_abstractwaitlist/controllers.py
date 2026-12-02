# This file is part of the Abstract Waiting List plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Abstract Waiting List plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

from flask import flash, redirect, request, session
from werkzeug.exceptions import Forbidden

from indico.core.db import db
from indico.core.plugins import url_for_plugin
from indico.modules.events.abstracts.models.abstracts import Abstract, AbstractState
from indico.modules.events.controllers.base import RHDisplayEventBase
from indico.modules.events.management.controllers.base import RHManageEventBase
from indico.modules.events.tracks.models.tracks import Track
from indico.web.forms.base import FormDefaults

from indico_abstractwaitlist import _, contract
from indico_abstractwaitlist.access import can_manage_track, can_view_track, viewable_tracks
from indico_abstractwaitlist.forms import AddEntryForm, PromoteForm, make_settings_form
from indico_abstractwaitlist.logic import (WaitlistError, add_entry, all_lists, dismiss, is_ready, list_for, list_types,
                                           move, open_spots, promote, record_opening, remove_entry, review_status,
                                           suggested_contrib_type)
from indico_abstractwaitlist.models.waitlist import OpeningReason, SpotOpening, WaitlistEntry
from indico_abstractwaitlist.notifications import notify_waitlisted
from indico_abstractwaitlist.views import WPWaitlistDisplay, WPWaitlistSettings


def _settings():
    from indico_abstractwaitlist.plugin import AbstractWaitlistPlugin
    return AbstractWaitlistPlugin.event_settings


def _author_message(event):
    from indico_abstractwaitlist.plugin import DEFAULT_AUTHOR_MESSAGE
    return _settings().get(event, 'author_message') or str(DEFAULT_AUTHOR_MESSAGE)


class RHWaitlistBase(RHDisplayEventBase):
    #: Read by core when building links to its abstract pages from ours.
    management = False

    def _check_access(self):
        RHDisplayEventBase._check_access(self)
        if not session.user:
            raise Forbidden


class RHIndex(RHWaitlistBase):
    def _process(self):
        tracks = viewable_tracks(self.event, session.user)
        if not tracks:
            raise Forbidden(_('You do not convene any track of this event.'))
        return redirect(url_for_plugin('abstractwaitlist.track', tracks[0]))


class RHTrackBase(RHWaitlistBase):
    # Arguments beyond the track's own locator must be listed, or core's URL
    # normalisation rejects the request as "invalid data".
    normalize_url_spec = {'locators': {lambda self: self.track},
                          'preserved_args': {'entry_id', 'direction', 'opening_id'}}
    needs_manage = True

    def _process_args(self):
        RHWaitlistBase._process_args(self)
        self.track = Track.query.with_parent(self.event).filter_by(id=request.view_args['track_id']).first_or_404()

    def _check_access(self):
        RHWaitlistBase._check_access(self)
        allowed = can_manage_track if self.needs_manage else can_view_track
        if not allowed(self.track, session.user):
            raise Forbidden

    def _back(self):
        return redirect(url_for_plugin('abstractwaitlist.track', self.track))


def _row(entry):
    abstract = entry.abstract
    status = review_status(abstract)
    return {
        'entry': entry,
        'abstract': abstract,
        # Without Review Assignment, core's average of every review.
        'score': status['score'] if status else abstract.score,
        'status': status,
        'recommendations': contract.first_value(contract.recommendations, abstract, default={}),
        'outcome': contract.first_value(contract.outcome_label, abstract),
        'discussion_url': contract.first_value(contract.discussion_url, abstract),
    }


class RHTrack(RHTrackBase):
    needs_manage = False

    def _process(self):
        lists = [(contrib_type, [_row(e) for e in items], open_spots(self.track, contrib_type))
                 for contrib_type, items in all_lists(self.track)]
        return WPWaitlistDisplay.render_template(
            'track.html', self.event, track=self.track, tracks=viewable_tracks(self.event, session.user),
            lists=lists, separate=len(lists) > 1, can_manage=can_manage_track(self.track, session.user),
            candidates=bool(_candidates(self.track)),
            ready_only=_settings().get(self.event, 'promote_ready_only'))


def _candidates(track):
    """Abstracts in the track still awaiting a decision and not yet listed anywhere."""
    listed = db.session.query(WaitlistEntry.abstract_id)
    return (Abstract.query
            .filter(Abstract.event_id == track.event_id, ~Abstract.is_deleted,
                    Abstract.state == AbstractState.submitted,
                    db.or_(Abstract.reviewed_for_tracks.any(Track.id == track.id),
                           Abstract.submitted_for_tracks.any(Track.id == track.id)),
                    ~Abstract.id.in_(listed))
            .order_by(Abstract.friendly_id)
            .all())


class RHAdd(RHTrackBase):
    def _process(self):
        candidates = _candidates(self.track)
        preselect = request.args.get('abstract_id', type=int)
        types = list_types(self.event)
        form = AddEntryForm(abstracts=candidates, list_types=types,
                            obj=FormDefaults(abstract_id=preselect, message=_author_message(self.event),
                                             list_choice='auto'))
        if form.validate_on_submit():
            abstract = next(a for a in candidates if a.id == form.abstract_id.data)
            choice = form.list_choice.data if 'list_choice' in form else 'main'
            if choice == 'auto':
                contrib_type = list_for(self.event, abstract.submitted_contrib_type)
            else:
                contrib_type = next((ct for ct in types if str(ct.id) == choice), None)
            try:
                entry = add_entry(abstract, self.track, session.user, rank=form.rank.data, note=form.note.data,
                                  contrib_type=contrib_type)
            except WaitlistError as exc:
                flash(str(exc), 'error')
            else:
                if form.notify_author.data:
                    notify_waitlisted(entry, form.message.data or _author_message(self.event))
                flash(_('#{id} added to the waiting list at rank {rank}.').format(id=abstract.friendly_id,
                                                                                    rank=entry.rank), 'success')
                return self._back()
        return WPWaitlistDisplay.render_template('add.html', self.event, track=self.track, form=form,
                                                 has_candidates=bool(candidates))


class RHEntryBase(RHTrackBase):
    def _process_args(self):
        RHTrackBase._process_args(self)
        self.entry = WaitlistEntry.query.filter_by(id=request.view_args['entry_id'],
                                                   track_id=self.track.id).first_or_404()


class RHMove(RHEntryBase):
    def _process_POST(self):
        rank = request.form.get('rank', type=int)
        direction = request.view_args.get('direction')
        if rank is not None:
            move(self.entry, rank=rank)
        elif direction in ('up', 'down', 'top', 'bottom'):
            move(self.entry, direction=direction)
        return self._back()


class RHRemove(RHEntryBase):
    def _process_POST(self):
        title = self.entry.abstract.verbose_title
        remove_entry(self.entry, session.user)
        flash(_('{} removed from the waiting list. It is still awaiting a decision.').format(title), 'success')
        return self._back()


class RHPromote(RHEntryBase):
    """Confirm and carry out a promotion: which place it fills, and what it is accepted as."""

    def _process(self):
        abstract = self.entry.abstract
        opening_id = request.values.get('opening_id', type=int)
        opening = (SpotOpening.query.filter_by(id=opening_id, track_id=self.track.id, resolved_dt=None).first()
                   if opening_id else None)
        if opening is None:
            spots = open_spots(self.track, self.entry.contrib_type)
            opening = spots[0] if spots else None
        default_type = (opening.left_abstract.accepted_contrib_type if opening and opening.left_abstract
                        and opening.contrib_type else None) or suggested_contrib_type(self.entry)
        form = PromoteForm(event=self.event, obj=FormDefaults(opening_id=opening.id if opening else '',
                                                              contrib_type=default_type))
        if not form.validate_on_submit():
            return WPWaitlistDisplay.render_template(
                'promote.html', self.event, track=self.track, entry=self.entry, abstract=abstract, form=form,
                opening=opening, ready=is_ready(abstract), status=review_status(abstract),
                ready_only=_settings().get(self.event, 'promote_ready_only'))
        try:
            email_sent = promote(self.entry, session.user, opening=opening, comment=form.comment.data,
                                 contrib_type=form.contrib_type.data if 'contrib_type' in form else None)
        except WaitlistError as exc:
            flash(str(exc), 'error')
        else:
            if email_sent:
                flash(_('{} accepted, and its authors have been sent the acceptance email.')
                      .format(abstract.verbose_title), 'success')
            else:
                flash(_('{} accepted. No email was sent: this event has no abstract notification for accepted '
                        'abstracts (Call for Abstracts > Email notifications).').format(abstract.verbose_title),
                      'warning')
        return self._back()


class RHOpeningDismiss(RHTrackBase):
    def _process_POST(self):
        opening = SpotOpening.query.filter_by(id=request.view_args['opening_id'], track_id=self.track.id,
                                              resolved_dt=None).first_or_404()
        dismiss(opening, session.user)
        flash(_('Dismissed.'), 'success')
        return self._back()


class RHOpeningReport(RHTrackBase):
    """For drop-outs Indico never hears of -- a presenter cancelling by email, say."""

    def _process_POST(self):
        list_id = request.form.get('list', type=int)
        contrib_type = next((ct for ct in list_types(self.event) if ct.id == list_id), None)
        record_opening(self.event, self.track, OpeningReason.manual, contrib_type=contrib_type)
        db.session.flush()
        flash(_('Open place recorded. Promote the next abstract when you are ready.'), 'success')
        return self._back()


class RHSettings(RHManageEventBase):
    # The menu entry is offered to abstract managers too, not only full managers.
    PERMISSION = 'abstracts'

    def _process(self):
        settings = _settings()
        form = make_settings_form(self.event)(obj=FormDefaults(**settings.get_all(self.event)))
        if form.validate_on_submit():
            settings.set_multi(self.event, form.data)
            flash(_('Settings saved.'), 'success')
            return redirect(url_for_plugin('abstractwaitlist.settings', self.event))
        return WPWaitlistSettings.render_template('settings.html', self.event, form=form,
                                                  tracks=viewable_tracks(self.event, session.user))
