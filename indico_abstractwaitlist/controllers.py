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
from indico_abstractwaitlist.forms import AddEntryForm, SettingsForm
from indico_abstractwaitlist.logic import (WaitlistError, add_entry, dismiss, entries, move, open_spots, promote,
                                           record_opening, remove_entry)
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


class RHTrack(RHTrackBase):
    needs_manage = False

    def _process(self):
        rows = []
        for entry in entries(self.track):
            abstract = entry.abstract
            rows.append({
                'entry': entry,
                'abstract': abstract,
                'score': abstract.score,
                'recommendations': contract.first_value(contract.recommendations, abstract, default={}),
                'outcome': contract.first_value(contract.outcome_label, abstract),
                'discussion_url': contract.first_value(contract.discussion_url, abstract),
            })
        return WPWaitlistDisplay.render_template(
            'track.html', self.event, track=self.track, tracks=viewable_tracks(self.event, session.user),
            rows=rows, openings=open_spots(self.track), can_manage=can_manage_track(self.track, session.user),
            candidates=bool(_candidates(self.track)))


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
        form = AddEntryForm(abstracts=candidates,
                            obj=FormDefaults(abstract_id=preselect, message=_author_message(self.event)))
        if form.validate_on_submit():
            abstract = next(a for a in candidates if a.id == form.abstract_id.data)
            try:
                entry = add_entry(abstract, self.track, session.user, rank=form.rank.data, note=form.note.data)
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
    def _process_POST(self):
        opening = None
        opening_id = request.form.get('opening_id', type=int)
        if opening_id:
            opening = SpotOpening.query.filter_by(id=opening_id, track_id=self.track.id, resolved_dt=None).first()
        abstract = self.entry.abstract
        try:
            email_sent = promote(self.entry, session.user, opening=opening)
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
        record_opening(self.event, self.track, OpeningReason.manual)
        db.session.flush()
        flash(_('Open place recorded. Promote the next abstract when you are ready.'), 'success')
        return self._back()


class RHSettings(RHManageEventBase):
    def _process(self):
        settings = _settings()
        form = SettingsForm(obj=FormDefaults(**settings.get_all(self.event)))
        if form.validate_on_submit():
            settings.set_multi(self.event, form.data)
            flash(_('Settings saved.'), 'success')
            return redirect(url_for_plugin('abstractwaitlist.settings', self.event))
        return WPWaitlistSettings.render_template('settings.html', self.event, form=form,
                                                  tracks=viewable_tracks(self.event, session.user))
