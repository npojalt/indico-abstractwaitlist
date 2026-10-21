# This file is part of the Abstract Waiting List plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Abstract Waiting List plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

from wtforms.fields import BooleanField, IntegerField, SelectField, TextAreaField
from wtforms.validators import DataRequired, NumberRange, Optional

from indico.web.forms.base import IndicoForm
from indico.web.forms.widgets import SwitchWidget

from indico_abstractwaitlist import _


class SettingsForm(IndicoForm):
    notify_on_opening = BooleanField(_('Email conveners when a place opens'), widget=SwitchWidget())
    author_message = TextAreaField(_('Default message to waitlisted authors'), render_kw={'rows': 5},
                                   description=_('Offered, editable, each time an abstract is put on the waiting '
                                                 'list. Leave empty for the built-in text.'))


class AddEntryForm(IndicoForm):
    abstract_id = SelectField(_('Abstract'), [DataRequired()], coerce=int)
    rank = IntegerField(_('Rank'), [Optional(), NumberRange(min=1)],
                        description=_('1 is promoted first. Leave empty to add at the end.'))
    note = TextAreaField(_('Note for the committee'), render_kw={'rows': 3})
    notify_author = BooleanField(_('Email the authors'), widget=SwitchWidget(), default=True)
    message = TextAreaField(_('Message to the authors'), render_kw={'rows': 5})

    def __init__(self, *args, abstracts, **kwargs):
        super().__init__(*args, **kwargs)
        self.abstract_id.choices = [(a.id, f'#{a.friendly_id} {a.title}') for a in abstracts]
