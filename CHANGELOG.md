# Changelog

## Unreleased

- CI now tests against Indico 3.3.15, the version the plugin is deployed
  on. The released wheel works unchanged on 3.3.15; there is nothing to
  reinstall.

## 0.1.1 (2026-12-02)

- Organisers with only the abstracts management permission can now open
  the settings page. Before, the menu entry was shown to them but
  the page refused them.

## 0.1.0 (2026-12-01)

- First version. See README.md for what it does.
- "Ready" column: whether an entry's reviews are complete and current (with
  Review Assignment), and an option to promote only ready abstracts.
- Separate waiting lists per contribution type (e.g. Poster) in each track.
- Promote is now a page showing the place being filled, with an "Accept as"
  contribution type.
- Japanese translation. Emails are sent in each recipient's language.
- Release workflow: tagging `v<version>` publishes the wheel, with compiled
  translations, on the GitHub release.
