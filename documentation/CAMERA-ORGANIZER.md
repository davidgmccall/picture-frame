# Camera Uploads: catalog admission and external organizer

The existing native receipt-based organizer is retained for installations that
have not provisioned an external organizer. If the external organizer launcher
is present, the native body defers rather than allowing two independent movers.
The deployment-specific cloud worker, launchers, protected-basename snapshot,
activation records and move journal are managed separately from this repository.
Do not enable the external worker merely by checking out this source.

The provisioned desktop catalog admission rule applies only to the existing
explicit host/catalog binding in `photo_scanner.camera_catalog`. Other hosts
and catalogs retain their previous scanner and legacy-import behavior. A new
root-level camera-upload identity is deferred until organization. For nested
camera paths, aliases and case-folded paths are checked, and a pre-existing
root row or root override prevents inference of a new identity. Existing exact
rows continue to receive ordinary metadata updates. No identities are merged
based only on a filename.

Legacy imports on the bound catalog apply this same rule within one immediate
transaction. An ambiguous or blocked new camera identity or override retains
the entire incoming transfer for review; other edits in that transfer are also
deferred. Established aliases and existing exact paths retain their normal
behavior. The non-provisioned import path is unchanged.

Do not replace the live catalog or revert either admission guard while an
external organizer is enabled. Pause the organizer first and re-establish its
catalog binding and baseline before resuming. Existing filename conflicts
remain untouched. A cloud move does not authorize deletion or merging of a
catalog record. Source archives for the private deployment belong in the
operator's source store, never in the public repository; do not publish
photographs, identity lists, private configuration, logs or deployment state.

The focused regression fixtures exercise scanner admission and atomic legacy
imports with temporary SQLite catalogs; the existing native relocation suite
continues to cover receipt handling. A release still requires the complete
Python and JavaScript CI gates and matching commits on both remotes.
