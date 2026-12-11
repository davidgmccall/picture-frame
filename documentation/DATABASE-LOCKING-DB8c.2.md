# DB8c.2 — Cache local availability query preparation

Cache validated parsed scan/runtime inventories by their opened-file identity,
size, mtime and ctime. Every query still opens with NOFOLLOW and NONBLOCK,
checks ownership/mode, verifies the catalog inode and checks root identity.
The read cache is private to the locked reader path; writers still read their
own independent copy under the existing runtime lock. Atomic replacement or
in-place changes invalidate the cached parse. Cache at most four parsed
snapshots, eight recovery states, and four encoded exclusion tuples. Reuse
sorted tuples until recovery changes the exclusions. Continue the bounded
round-robin recovery and bind JSON as a SQL parameter as before. No schema,
SQLite journal, synchronization, selection, or production configuration change.
Cold loads, large SQL exclusion-list processing and file stat calls still cost
time. The cache does not eliminate the initial parsing or SQL JSON processing.
Tests report cold/warm timing rather than assuming a hardware-dependent limit.
