# SPDX-License-Identifier: Apache-2.0
"""Keep command logs and a summary of the checks run in this invocation."""
import json
import subprocess


def run(folder, label, args, *, code=0, expect=""):
    log = folder / (label + ".log")
    proc = subprocess.run(args, cwd=folder, text=True, capture_output=True)
    text = proc.stdout + proc.stderr
    log.write_text(text)
    if proc.returncode != code or expect not in text:
        raise SystemExit(f"Unexpected result from {label} ({proc.returncode}), see {log}\n{text[-1400:]}")
    return proc


def revision(root):
    """Source archives have no verifiable Git identity."""
    if not (root / ".git").exists():
        return None
    try:
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
        dirty = subprocess.check_output(["git", "status", "--porcelain"], cwd=root)
    except (OSError, subprocess.CalledProcessError):
        return None
    return dict(commit=head, dirty=bool(dirty))


def verify(path, tier, steps, sources):
    """A partial run or a failed check must never leave a passing verdict."""
    path.parent.mkdir(parents=True, exist_ok=True)
    results = dict.fromkeys(steps, "pending")
    report = dict(tier=tier, status="incomplete", checks=results)

    def save():
        path.write_text(json.dumps(report, indent=2) + "\n")

    report["sources"] = {name: revision(root) for name, root in sources.items()}
    save()
    for name, step in steps.items():
        print(f"Checking {name}…", flush=True)
        try:
            step()
        except BaseException:
            results[name] = report["status"] = "failed"
            save()
            raise
        results[name] = "passed"
        save()
    report["status"] = "passed"
    save()
