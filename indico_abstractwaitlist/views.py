# This file is part of the Abstract Waiting List plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Abstract Waiting List plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

from indico.core.plugins import WPJinjaMixinPlugin
from indico.modules.events.management.views import WPEventManagement
from indico.modules.events.views import WPConferenceDisplayBase


class WPWaitlistDisplay(WPJinjaMixinPlugin, WPConferenceDisplayBase):
    menu_entry_plugin = 'abstractwaitlist'
    menu_entry_name = 'waitlist'


class WPWaitlistSettings(WPJinjaMixinPlugin, WPEventManagement):
    sidemenu_option = 'abstractwaitlist'
