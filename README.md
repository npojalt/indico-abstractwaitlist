# Abstract Waiting List plugin for Indico

A ranked reserve of abstracts per track, and one-click promotion when an
accepted presenter's place opens.

- **Waiting list per track.** Put undecided abstracts on a track's list at
  any rank, with a note for the committee and, optionally, an editable email
  telling the authors. Reorder with up/down/top/bottom or by typing a rank.
  The list shows each abstract's review score and, when the other
  abstract-review plugins are installed, the reviewers' recommendations and
  a link to its discussion.
- **Ready or not.** With Review Assignment, each entry shows whether its
  reviews are complete -- every review it should have is in, and none
  predates its latest revision -- or how far they have got. The score is the
  mean of the reviews that count. A setting allows promoting only abstracts
  that are ready.
- **Separate lists by contribution type.** Organisers can give chosen types
  (e.g. Poster) a list of their own in each track. An abstract goes on the
  list for its type, and a place opened by a departing abstract belongs to
  the list for that abstract's type.
- **Noticing an open place.** The plugin records an opening, and emails the
  track's conveners, when:
  - an accepted abstract is withdrawn;
  - its acceptance is reset or changed;
  - its contribution is deleted.

  For drop-outs Indico never hears about, there is an "A place opened in
  this track" button.
- **Promote.** A promote page shows which place the abstract fills and
  whether its reviews are complete, and asks what to accept it as: the
  list's type, else the type most reviewers proposed, else the type it was
  submitted as. Accepting goes through Indico's own judgment, so the
  contribution is created and Indico's acceptance notification goes out as
  usual. The open place is marked as filled.
- **Housekeeping.** An abstract leaves the list as soon as it is decided
  any other way.

Changing the list or promoting needs judging rights: organisers, or
conveners where the event lets conveners judge. Other conveners can view it.

## Use

1. Install, enable `abstractwaitlist` in `PLUGINS`, and run
   `indico db --plugin abstractwaitlist upgrade`.
2. In a conference, switch on **Abstract waiting list** under *Features*.
3. Optionally edit the defaults under *Workflows > Waiting list*. Conveners
   use the "Waiting list" menu entry.

Promotion sends an email only if the event has an abstract notification for
accepted abstracts (*Call for Abstracts > Email notifications*). The page
says whether one was sent.

## Development

    pytest tests   # with INDICO_TEST_DATABASE_URI set

## Licence

MIT -- see `LICENSE`.
