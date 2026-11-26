"""Packaged launcher for the local browser-based workbench."""
import argparse
import json
import logging
import os
from pathlib import Path
import sys
import time
from urllib.request import urlopen
import uuid
import webbrowser

from app.font_projects import atomic_json
from app.server import make_server


def data_home():
    configured = os.environ.get('PENLESS_CHART_DATA_DIR')
    if configured:
        return Path(configured)
    if sys.platform == 'win32':
        app_data = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData' / 'Local'))
    elif sys.platform == 'darwin':
        app_data = Path.home() / 'Library' / 'Application Support'
    else:
        app_data = Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local' / 'share'))
    return app_data / 'PenlessChart'


def acquire(lock):
    try:
        if sys.platform == 'win32':
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def running_url(state):
    # A second launch may occur while the first is still loading assets.
    for _ in range(25):
        try:
            saved = json.loads(state.read_text(encoding='utf-8'))
            port = int(saved['port'])
            url = f'http://127.0.0.1:{port}'
            with urlopen(url+'/api/desktop-info', timeout=.3) as response:
                if json.load(response)['instance'] == saved['instance']:
                    return url
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(.12)
    raise RuntimeError('已有工作台正在启动。请稍等几秒再打开。')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', type=Path, default=data_home())
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    root = args.data_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=root/'desktop.log', encoding='utf-8', level=logging.INFO)
    state = root/'desktop.json'

    try:
        with (root/'desktop.lock').open('a+b') as lock:
            if not acquire(lock):
                if not args.no_browser:
                    webbrowser.open(running_url(state))
                return
            with make_server(root, 0) as server:
                server.desktop_instance = uuid.uuid4().hex
                port = server.server_port
                atomic_json(state, {'port':port, 'instance':server.desktop_instance})
                try:
                    if not args.no_browser:
                        webbrowser.open(f'http://127.0.0.1:{port}')
                    server.serve_forever()
                finally:
                    state.unlink(missing_ok=True)
    except Exception:
        logging.exception('工作台无法启动')
        raise


if __name__ == '__main__':
    main()
