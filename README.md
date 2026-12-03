# termux-automation

Reusable hybrid shell and pure Python standard-library automation framework for Termux.

## Layout

- `bin/automation` (`0700`): Entrypoint for `core.runner` with isolated state/lock directories.
- `bin/health-check` (`0700`): Portable `df -P` disk check using `lib/common.sh`.
- `lib/common.sh` (`0600`): Directory mode (`0700`), BusyBox/POSIX `df -P` parser, and notification helper.
- `core/atomic.py` (`0600`): Same-directory temp file + `os.replace` atomic writer (`0600` files).
- `core/locking.py` (`0600`): `fcntl.flock` advisory lock with diagnostic PID metadata.
- `core/reporting.py` (`0600`): JSON config/state loader and failure history helper.
- `core/runner.py` (`0600`): `subprocess.run(timeout=...)` check runner and atomic state writer.
- `config/checks.json` (`0600`): Default check configuration.
- `tests/` (`0600`): Standard-library `unittest` suite using temporary directories.
