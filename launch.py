"""Start the offline distribution using the wheels shipped beside this script."""
import os
from pathlib import Path
import platform
from contextlib import contextmanager
import subprocess
import sys
import sysconfig
import venv

VERSION = '0.2.6'
ROOT = Path(__file__).resolve().parent


def bundle_target():
    if sys.platform == 'darwin' and platform.machine() == 'arm64':
        return 'macos-arm64'
    if sys.platform == 'win32' and sysconfig.get_platform() == 'win-amd64':
        return 'windows-x64'
    raise SystemExit('This bundle supports Apple Silicon with native Python and Windows with x64 Python.')


@contextmanager
def setup_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as lock:
        try:
            if os.name == 'nt':
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
        else:
            yield True


def main():
    if sys.version_info[:2] != (3, 12):
        raise SystemExit('Penless Chart offline bundles require Python 3.12.')
    wheelhouse = ROOT/'wheelhouse'
    if not wheelhouse.is_dir():
        raise SystemExit('Extract the offline ZIP, or follow the source setup in README.md.')
    target = bundle_target()
    shared = wheelhouse/'common'
    platform_wheels = wheelhouse/target
    if not shared.is_dir() or not platform_wheels.is_dir():
        raise SystemExit('The offline bundle is incomplete. Extract all files from the ZIP.')
    environment = ROOT/'.venv'/target
    python = environment/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    stamp = environment/('.penless-chart-' + VERSION)
    interpreter = f'{Path(sys._base_executable).resolve()}\n{sys.version}\n'

    def ready():
        try:
            return python.is_file() and stamp.read_text(encoding='utf-8') == interpreter
        except FileNotFoundError:
            return False

    if not ready():
        with setup_lock(environment.with_suffix('.lock')) as acquired:
            if not acquired:
                print('Penless Chart is preparing its Python environment in another window.', flush=True)
                return 0
            if not ready():
                print(f'Setting up Penless Chart for {target} from the offline bundle...', flush=True)
                venv.EnvBuilder(with_pip=True, clear=True).create(environment)
                subprocess.run([str(python), '-I', '-B', '-m', 'pip', '--isolated', '--disable-pip-version-check',
                                'install', '--no-index', '--no-cache-dir', '--only-binary=:all:',
                                '--find-links', str(shared), '--find-links', str(platform_wheels),
                                f'penless-chart=={VERSION}'], check=True)
                stamp.write_text(interpreter, encoding='utf-8')
    return subprocess.call([str(python),'-I','-B','-m','app.desktop','--data-dir',str(ROOT/'data'),*sys.argv[1:]])


if __name__=='__main__':
    raise SystemExit(main())
