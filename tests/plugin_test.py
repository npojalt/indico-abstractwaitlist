# This file is part of the Abstract Waiting List plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Abstract Waiting List plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

import pytest
from flask import session
from werkzeug.exceptions import Forbidden

from indico_abstractwaitlist.controllers import RHSettings


@pytest.mark.usefixtures('request_context')
@pytest.mark.parametrize('rh_cls', (RHSettings,))
def test_abstract_managers_can_open_the_settings_pages(dummy_event, create_user, rh_cls):
    abstracts_manager = create_user(401, email='abstracts@example.com')
    outsider = create_user(402, email='outsider@example.com')
    dummy_event.update_principal(abstracts_manager, add_permissions={'abstracts'})
    rh = rh_cls()
    rh.event = dummy_event
    session.set_session_user(abstracts_manager)
    rh._check_access()
    session.set_session_user(outsider)
    with pytest.raises(Forbidden):
        rh._check_access()
