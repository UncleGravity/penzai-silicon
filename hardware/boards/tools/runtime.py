"""Small, standard-library helpers shared by hardware checks. No CAD imports."""
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile

if not __debug__:
    raise RuntimeError('Hardware checks require Python without -O/PYTHONOPTIMIZE')

HW = Path(__file__).resolve().parents[1]
MAC = Path('/Applications/KiCad/KiCad.app/Contents')


def checks_dir():
    return Path(os.environ.get('KICAD_AGENT_CHECKS_DIR', HW.parents[1] / 'build/boards/checks'))


def cli_path():
    return os.environ.get('KICAD_CLI') or shutil.which('kicad-cli') or str(MAC / 'MacOS/kicad-cli')


def python_path():
    return os.environ.get('KICAD_PYTHON', str(MAC / 'Frameworks/Python.framework/Versions/3.9/bin/python3'))


def library_root():
    return Path(os.environ.get('KICAD_FOOTPRINT_DIR', MAC / 'SharedSupport/footprints'))


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.' + path.name, dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, indent=2)
            stream.write('\n')
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def executable(value):
    resolved = shutil.which(str(value))
    if not resolved:
        raise ValueError('Executable unavailable: ' + str(value))
    return str(Path(resolved).resolve())


def _text(value):
    return value.decode(errors='replace') if isinstance(value, bytes) else value or ''


def run_command(command, log_path, env=None, findings_codes=(1,), timeout=300):
    """Do not retry; keep tool failure distinct from ordinary check findings."""
    command = [str(x) for x in command]
    result = {'command': command, 'exit_code': None, 'status': 'error'}
    try:
        proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, env=env, start_new_session=(os.name == 'posix'))
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            # A checker may itself have a native child. Terminate only this new
            # process group before publishing its interrupted report directory.
            try:
                if os.name == 'posix':
                    os.killpg(proc.pid, signal.SIGKILL)
                else:
                    proc.kill()
            except ProcessLookupError:
                pass
            try:
                stdout, stderr = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                stdout, stderr = exc.stdout, exc.stderr
            output = _text(stdout) + _text(stderr)
            result['error'] = 'Timed out after ' + str(timeout) + ' seconds'
            Path(log_path).write_text(output + '\n' + result['error'] + '\n')
            return result
        result['exit_code'] = proc.returncode
        output = stdout + stderr
        if proc.returncode == 0:
            result['status'] = 'ok'
        elif proc.returncode in findings_codes:
            result['status'] = 'findings'
        else:
            result['error'] = ('Terminated by signal ' + str(-proc.returncode) if proc.returncode < 0
                               else 'Unexpected process exit ' + str(proc.returncode))
    except OSError as exc:
        output = ''
        result['error'] = str(exc)
    if result.get('error'):
        output += '\n' + result['error'] + '\n'
    Path(log_path).write_text(output)
    return result


def require_artifacts(result, paths):
    """A bare exit 1 without a fresh report is not an established design finding."""
    if result['status'] == 'error':
        return result
    try:
        for path in paths:
            path = Path(path)
            if not path.is_file():
                raise ValueError('Expected output missing: ' + str(path))
            if path.suffix == '.json':
                report = json.loads(path.read_text())
                if not isinstance(report, dict):
                    raise ValueError('Report is not a JSON object: ' + str(path))
                if report.get('infrastructure_failed') or report.get('status') in (
                        'CHECK_ERROR', 'BOARD_CHANGED_DURING_CHECK', 'incomplete'):
                    raise ValueError('Report records an incomplete check: ' + str(path))
    except (OSError, ValueError) as exc:
        result.update(status='error', error=str(exc))
    return result
