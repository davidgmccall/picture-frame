# Phase 34a — Runtime health monitoring

The display poll logs Python process RSS (MiB), open file descriptors and OS thread count on its first eligible cycle and every 900 seconds thereafter. A monotonic clock avoids wall-clock changes. Failed samples are logged and retried at the next interval; they do not trigger recovery. Existing psutil dependency is reused. The monitor does not sample the Node child process or detect a stalled GUI loop independently. No thresholds or automatic restarts are introduced.
