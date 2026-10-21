# This file is part of the Abstract Waiting List plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Abstract Waiting List plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

from indico.core.notifications import make_email, send_email
from indico.web.flask.templating import get_template_module

from indico_abstractwaitlist.util import abstract_managers, track_conveners


def notify_opening(opening):
    """Tell the track's conveners a place opened, with the waiting list one click away."""
    event = opening.left_abstract.event if opening.left_abstract else opening.track.event
    users = track_conveners(opening.track) if opening.track else abstract_managers(event)
    recipients = {u.email for u in users}
    if not recipients:
        return
    tpl = get_template_module('abstractwaitlist:emails/opening.txt', event=event, opening=opening)
    send_email(make_email(bcc_list=recipients, template=tpl), event, 'Waiting list')


def notify_waitlisted(entry, text):
    """Tell the authors their abstract is on the waiting list."""
    abstract = entry.abstract
    recipients = {abstract.submitter.email}
    recipients |= {link.person.email for link in abstract.primary_authors if link.person.email}
    tpl = get_template_module('abstractwaitlist:emails/waitlisted.txt', abstract=abstract, entry=entry, text=text)
    send_email(make_email(bcc_list=recipients, template=tpl), abstract.event, 'Waiting list')
