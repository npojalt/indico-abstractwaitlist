# This file is part of the Abstract Waiting List plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Abstract Waiting List plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

from wtforms.fields import BooleanField, HiddenField, IntegerField, SelectField, TextAreaField
from wtforms.validators import DataRequired, NumberRange, Optional
from wtforms_sqlalchemy.fields import QuerySelectField

from indico.web.forms.base import IndicoForm
from indico.web.forms.fields import IndicoSelectMultipleCheckboxField
from indico.web.forms.widgets import SwitchWidget

from indico_abstractwaitlist import _


class SettingsForm(IndicoForm):
    notify_on_opening = BooleanField(_('Email conveners when a place opens'), widget=SwitchWidget())
    author_message = TextAreaField(_('Default message to waitlisted authors'), render_kw={'rows': 5},
                                   description=_('Offered, editable, each time an abstract is put on the waiting '
                                                 'list. Leave empty for the built-in text.'))
    list_types = IndicoSelectMultipleCheckboxField(_('Separate lists'), coerce=int,
                                                   description=_('Contribution types that get a waiting list of '
                                                                 'their own in each track -- e.g. Poster, so that '
                                                                 'a withdrawn poster is offered to the next '
                                                                 'poster. Everything else shares the main list.'))
    promote_ready_only = BooleanField(_('Promote only abstracts whose reviews are complete'), widget=SwitchWidget(),
                                      description=_('With Review assignment: an abstract can be promoted only once '
                                                    'every review it should have is in and none predates its '
                                                    'latest revision.'))


def make_settings_form(event):
    choices = [(ct.id, ct.name) for ct in event.contribution_types.order_by('name')]

    class _SettingsForm(SettingsForm):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.list_types.choices = choices
            if not choices:
                del self.list_types

    return _SettingsForm


class AddEntryForm(IndicoForm):
    abstract_id = SelectField(_('Abstract'), [DataRequired()], coerce=int)
    list_choice = SelectField(_('List'), description=_("Which of the track's waiting lists it goes on."))
    rank = IntegerField(_('Rank'), [Optional(), NumberRange(min=1)],
                        description=_('1 is promoted first. Leave empty to add at the end.'))
    note = TextAreaField(_('Note for the committee'), render_kw={'rows': 3})
    notify_author = BooleanField(_('Email the authors'), widget=SwitchWidget(), default=True)
    message = TextAreaField(_('Message to the authors'), render_kw={'rows': 5})

    def __init__(self, *args, abstracts, list_types, **kwargs):
        super().__init__(*args, **kwargs)
        self.abstract_id.choices = [(a.id, f'#{a.friendly_id} {a.title}') for a in abstracts]
        if list_types:
            self.list_choice.choices = ([('auto', _('By its contribution type')), ('main', _('Main list'))]
                                        + [(str(ct.id), _('{} list').format(ct.name)) for ct in list_types])
        else:
            del self.list_choice


class PromoteForm(IndicoForm):
    opening_id = HiddenField()
    contrib_type = QuerySelectField(_('Accept as'), [Optional()], get_label='name', allow_blank=True,
                                    blank_text=_('The type it was submitted as'))
    comment = TextAreaField(_('Judgment comment'), render_kw={'rows': 3},
                            description=_("Stored with Indico's judgment, as for any accepted abstract."))

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        self.contrib_type.query = event.contribution_types.order_by('name')
        if not event.contribution_types.count():
            del self.contrib_type
