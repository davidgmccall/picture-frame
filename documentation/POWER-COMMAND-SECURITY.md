# Noninteractive shutdown and reboot

## Incident and behavior

A frame running without an interactive terminal may fail to shut down or reboot
when sudo requests a password. The application formerly stopped its workers and
GUI before discovering that failure. On raspad, the sudo journal confirmed a
failed PAM conversation and the noninteractive authorization checks returned 1.

The frame now checks the requested fixed command using `sudo -n -l` before
changing the display state. Failure is reported through the usual exception
logger and notification path, including captured stderr (or the exception
message when stderr is empty). The frame stays running if that check fails.
After a successful check, the existing cooperative cleanup runs before executing
`sudo -n` with the same command. Neither operation reads stdin or prompts for a
password. Both have a ten-second subprocess timeout. A second state check under
the display lock prevents duplicate cleanup if shutdown starts during preflight.
The optional startup renice attempt also uses `sudo -n` and does not read stdin;
its existing nonfatal return-status handling is unchanged.

## Host-local authorization

For a dedicated frame account named `dgmpi`, edit with:

```sh
sudo visudo -f /etc/sudoers.d/99-picture-frame
```

Use the following exact rules (substitute the actual frame user if different):

```sudoers
dgmpi ALL=(root) NOPASSWD: /sbin/shutdown --no-wall now
dgmpi ALL=(root) NOPASSWD: /sbin/reboot --no-wall now
```

Do not grant `NOPASSWD: ALL` or unrestricted `/usr/bin/systemctl`, even on a
system where shutdown and reboot are symbolic links to systemctl. Verify owner,
mode and syntax:

```sh
sudo chown root:root /etc/sudoers.d/99-picture-frame
sudo chmod 440 /etc/sudoers.d/99-picture-frame
sudo visudo -c
```

As the frame account, clear cached credentials and check without executing the
power commands:

```sh
sudo -k
sudo -n -l /sbin/shutdown --no-wall now
printf 'Shutdown authorization: %s\n' "$?"
sudo -n -l /sbin/reboot --no-wall now
printf 'Reboot authorization: %s\n' "$?"
```

Both listing operations should return zero on the configured frame. Review the
actual NOPASSWD rules as well: listing authorization depends on sudo's listing
policy and cached credentials, and does not guarantee that a later invocation
will run without a password. After installing the rules, test the real menu
commands when the device can safely shut down or reboot. These privileges also
apply to any process running as the frame account; restrict web access and do
not expose unauthenticated power controls to untrusted networks. The same rules
support GUI, web and automatic recovery power commands.

## Failure boundaries

The preflight is advisory, not an atomic authorization/execution transaction.
Policy or system conditions can change after it succeeds. If actual execution
fails or times out after cleanup, the application reports the failure and exits
as before; relaunch manually or through the normal supervisor if needed. A
timeout does not prove that a shutdown request had no effect; do not
immediately retry automatically. The application never modifies sudoers itself.
No renice permission is required for ordinary frame operation.

## Verification

Headless tests mock all power command invocations. They cover the exact
noninteractive arguments, denied authorization before cleanup, successful
cleanup order, failure after cleanup, stderr reporting, missing executables,
timeouts and errors without stderr. No test issues a real shutdown or reboot.
The full Python test suite and separate deployment coverage gate must pass.
