"""Frozen executable dispatcher; internal roles never relaunch the desktop."""
import os
from pathlib import Path
import sys
import traceback


def log_stream(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = path.open('a', encoding='utf-8', buffering=1)
    sys.stdout = sys.stderr = stream


def main():
    from tuning_companion.app_runtime import default_data_dir
    if sys.stdin is None:
        sys.stdin = open(os.devnull, 'r')
    if sys.stdout is None:
        sys.stdout = open(os.devnull, 'w')
    if sys.stderr is None:
        sys.stderr = sys.stdout
    args = sys.argv[1:]
    if args and args[0] == '--apex-server':
        args = args[1:]
        data = Path(args[args.index('--data-dir') + 1]) if '--data-dir' in args else default_data_dir()
        log_stream(data / 'launcher/helper.log')
        sys.argv = [sys.argv[0]] + args
        from tuning_companion import server
        try:
            server.main()
        except BaseException:
            traceback.print_exc()
            raise
        return 0
    if args and args[0] == '--apex-studio-worker':
        if len(args) != 2:
            return 2
        log_stream(Path(args[1]) / 'worker.log')
        import apex_studio_worker
        try:
            apex_studio_worker.main(args[1:])
        except BaseException:
            traceback.print_exc()
            return 1
        return 0
    if args and args[0] == '--diagnose-package':
        # Offline dependency/resource probe; never discovers or controls a game.
        from tuning_companion.package_check import main as check
        return check(args[1:])
    from tuning_companion.launcher import main as launch
    return launch(args)


if __name__ == '__main__':
    raise SystemExit(main())
