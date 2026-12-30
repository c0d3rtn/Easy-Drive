# Third-party notices

DriveFlow redistributes the following third-party assets. They are stored locally in the project
(`assets/icons/`) and bundled into the executable; nothing is fetched from the internet at runtime.

## Fluent UI System Icons

- Source: https://github.com/microsoft/fluentui-system-icons, release **1.1.348** (pinned)
- Copyright (c) 2020 Microsoft Corporation
- License: MIT. Full text: `assets/icons/fluent/LICENSE.txt`
- Used for every icon in the interface (see `app/ui/icons/icon_manager.py` for the semantic registry).

Run `python scripts/fetch_icons.py` to re-download the pinned set (development time only).

## Python libraries

PySide6 (LGPL-3.0), google-auth, google-auth-oauthlib, requests, cryptography and others are used
under their respective licenses. DriveFlow does **not** use PySide6-Fluent-Widgets (QFluentWidgets):
it is GPL-3.0 for free use and needs a paid commercial license for closed-source distribution, so the
Fluent look is implemented natively with PySide6 instead.
