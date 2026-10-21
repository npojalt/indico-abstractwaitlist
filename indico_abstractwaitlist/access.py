# This file is part of the Abstract Waiting List plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Abstract Waiting List plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

def can_view_track(track, user):
    """Abstract managers and the track's conveners see its waiting list."""
    return bool(user) and (track.event.can_manage(user, permission='abstracts') or track.can_convene(user))


def can_manage_track(track, user):
    """Changing the list or promoting takes judging rights: managers, or conveners where they may judge."""
    if not user:
        return False
    event = track.event
    if event.can_manage(user, permission='abstracts'):
        return True
    return event.cfa.allow_convener_judgment and track.can_convene(user)


def viewable_tracks(event, user):
    if not user:
        return []
    return [t for t in event.tracks if can_view_track(t, user)]
