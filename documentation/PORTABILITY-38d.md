# Phase 38d — Dependency audit

Split core runtime, XMP scanning and optional MMS dependencies into separate requirements files. Both optional profiles include core requirements. Removed pyimgur from declarations because no Python source references it. Retained the pinned legacy ClickSend Git revision; both MMS providers are used for balance comparison. Existing development requirements and Node dependency declarations are unchanged. Express is the only direct Node dependency and matches the lockfile. Use npm ci for locked Node installation.

Python regression: 360 tests passed in 4.667 seconds; 3143 statements and 848 branches, none missed. The changes affect installation declarations and documentation only. Fresh dependency installation, remote SDK availability, vulnerability auditing, live messaging and HTTP integration were not verified. Python versions remain unpinned except for the existing ClickSend revision. Existing environments and personal startup script are unchanged.
