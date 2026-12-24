"""Facts every result file records: machine, versions, commit, and the exact command."""
import json
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

RESULTS = Path(__file__).resolve().parent / 'results'
PACKAGES = ('numpy', 'onnxruntime', 'tokenizers', 'fastapi', 'uvicorn', 'sqlalchemy')


def _version(name):
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def environment():
    git = lambda *a: subprocess.run(['git', *a], capture_output=True, text=True, check=False).stdout.strip()
    cpu = next((l.split(':', 1)[1].strip() for l in open('/proc/cpuinfo') if l.startswith('model name')), None) if os.path.exists('/proc/cpuinfo') else None
    return {'command': 'python -m ' + Path(sys.argv[0]).resolve().relative_to(Path.cwd()).with_suffix('').as_posix().replace('/', '.') + ' ' + ' '.join(sys.argv[1:]),
            'commit': git('rev-parse', 'HEAD'), 'uncommitted_changes': bool(git('status', '--porcelain', '--', 'backend', 'eval', 'benchmarks/*.py')),
            'measured_at': datetime.now(timezone.utc).isoformat(timespec='seconds'), 'python': platform.python_version(), 'os': platform.platform(),
            'cpu': cpu or platform.processor(), 'cpu_count': os.cpu_count(), 'packages': {p: _version(p) for p in PACKAGES}}


def write(name, payload):
    RESULTS.mkdir(exist_ok=True); path = RESULTS / f'{name}.json'
    path.write_text(json.dumps({**payload, 'environment': environment()}, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    print(f'wrote {path.relative_to(Path.cwd())}')
