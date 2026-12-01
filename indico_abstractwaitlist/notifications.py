# This file is part of the Abstract Waiting List plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Abstract Waiting List plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

from collections import defaultdict

from indico.core.notifications import make_email, send_email
from indico.util.i18n import force_locale
from indico.web.flask.templating import get_template_module

from indico_abstractwaitlist.util import abstract_managers, track_conveners


def _user_locale(user):
    return user.settings.get('lang') if user else None


def _send_per_locale(recipients, render, event, module):
    """BCC one email per recipient language, each rendered in that language.

    Core sends notifications in the recipient's language, not the language of
    whoever clicked. A recipient without a language setting (or without an
    account) gets the server default.

    :param recipients: ``{email: locale or None}``
    :param render: called with the locale forced; returns the template module
    """
    by_locale = defaultdict(set)
    for email, locale in recipients.items():
        by_locale[locale].add(email)
    for locale, emails in by_locale.items():
        with force_locale(locale):
            email = make_email(bcc_list=emails, template=render())
        send_email(email, event, module)


def notify_opening(opening):
    """Tell the track's conveners a place opened, with the waiting list one click away."""
    event = opening.left_abstract.event if opening.left_abstract else opening.track.event
    users = track_conveners(opening.track) if opening.track else abstract_managers(event)
    recipients = {u.email: _user_locale(u) for u in users}
    if not recipients:
        return
    _send_per_locale(recipients, lambda: get_template_module('abstractwaitlist:emails/opening.txt', event=event,
                                                             opening=opening),
                     event, 'Waiting list')


def notify_waitlisted(entry, text):
    """Tell the authors their abstract is on the waiting list."""
    abstract = entry.abstract
    recipients = {link.person.email: _user_locale(link.person.user)
                  for link in abstract.primary_authors if link.person.email}
    recipients[abstract.submitter.email] = _user_locale(abstract.submitter)
    _send_per_locale(recipients, lambda: get_template_module('abstractwaitlist:emails/waitlisted.txt',
                                                             abstract=abstract, entry=entry, text=text),
                     abstract.event, 'Waiting list')
