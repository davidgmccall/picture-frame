# DB8d.1c: broad regression repairs

Base: 63a0eea2113cc25315f8e119cd1057757de6e667. Full source capture: 160 checksums.

Restore dynamic legacy import-directory changes in scanner connection selection while retaining the cached gate decision for unchanged configuration and the lazy local connection when fenced. Existing Connection-level legacy guards still apply. The additional availability-history check accounts for the sixth legacy connection in the two-photo scan.

Repair obsolete fixtures: lock acquire/release; independent notification dedup state; initialized collage row; temporary catalog identity; explicit disabled synchronization for legacy GUI paths; in-place restore vs export; actual read/update methods and navigation delegation. Existing focused synchronization and availability tests remain intact. The corrected import-safe regression entry point avoids recursive discovery in multiprocessing children.

No schema or live catalog changes. Full regression on an isolated Git export must pass before installation; the four known Pushover integration skips are reported separately. No restart commands; automatic source monitoring may react to a shared source change.
