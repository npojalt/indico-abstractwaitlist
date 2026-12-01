# This file is part of the Abstract Waiting List plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Abstract Waiting List plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

from indico.core.plugins import IndicoPluginBlueprint

from indico_abstractwaitlist.controllers import (RHAdd, RHIndex, RHMove, RHOpeningDismiss, RHOpeningReport, RHPromote,
                                                 RHRemove, RHSettings, RHTrack)


# Every URL below 404s unless the event has the Abstract Waiting List feature on.
blueprint = IndicoPluginBlueprint('abstractwaitlist', __name__, url_prefix='/event/<int:event_id>',
                                  event_feature='abstractwaitlist')

blueprint.add_url_rule('/manage/waiting-list/', 'settings', RHSettings, methods=('GET', 'POST'))

blueprint.add_url_rule('/waiting-list/', 'index', RHIndex)
blueprint.add_url_rule('/waiting-list/<int:track_id>/', 'track', RHTrack)
blueprint.add_url_rule('/waiting-list/<int:track_id>/add', 'add', RHAdd, methods=('GET', 'POST'))
blueprint.add_url_rule('/waiting-list/<int:track_id>/<int:entry_id>/move', 'move_rank', RHMove, methods=('POST',))
blueprint.add_url_rule('/waiting-list/<int:track_id>/<int:entry_id>/move/<any(up,down,top,bottom):direction>',
                       'move', RHMove, methods=('POST',))
blueprint.add_url_rule('/waiting-list/<int:track_id>/<int:entry_id>/remove', 'remove', RHRemove, methods=('POST',))
blueprint.add_url_rule('/waiting-list/<int:track_id>/<int:entry_id>/promote', 'promote', RHPromote,
                       methods=('GET', 'POST'))
blueprint.add_url_rule('/waiting-list/<int:track_id>/openings/report', 'opening_report', RHOpeningReport,
                       methods=('POST',))
blueprint.add_url_rule('/waiting-list/<int:track_id>/openings/<int:opening_id>/dismiss', 'opening_dismiss',
                       RHOpeningDismiss, methods=('POST',))
