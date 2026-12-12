"""Build a local collaborator kit containing the quickstart and its reviewed inputs."""

import csv
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

from .assets import DEFAULT_MODEL_ROOT, PACKAGE_SHA256, verify_package

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def main():
    files = {ROOT / "audio-intent", ROOT / "LICENSE", HERE / "README.md", HERE / "pyproject.toml",
             HERE / "uv.lock", HERE / "cli.py", HERE / "assets.py", HERE / "inference.py", HERE / "package_kit.py",
             HERE / "data/README.md", HERE / "lean.py", ROOT / "verification/unit/test_audio_lean.py"}
    for name in PACKAGE_SHA256:
        verify_package(DEFAULT_MODEL_ROOT, name)
        files.update(DEFAULT_MODEL_ROOT / name / leaf for leaf in ("package.json", "frontend.onnx", "full.onnx"))
    for manifest in (HERE / "data/smoke.csv", HERE / "data/dev.csv"):
        files.add(manifest)
        with manifest.open(encoding="utf-8", newline="") as stream:
            for row in csv.DictReader(stream):
                wav = (manifest.parent / row["wav"]).resolve()
                wav.relative_to(ROOT / "artifacts/ml/datasets/fish-intent/audio")
                files.add(wav)
    output = ROOT / "build/ml/audio-intent/hackathon-kit.tar.gz"
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temp:
        staged = Path(temp) / output.name
        guide = Path(temp) / "README.md"
        guide.write_text("# Audio intent quickstart\n\nInstall uv and run `./audio-intent compare --smoke`, "
                         "then `./audio-intent compare`.\n\n"
                         "[Full guide](verification/benchmarks/audio_intent/README.md)\n", encoding="utf-8")
        with tarfile.open(staged, mode="w:gz", compresslevel=3) as archive:
            archive.add(guide, arcname="README.md")
            for path in sorted(files):
                archive.add(path, arcname=path.relative_to(ROOT), recursive=False)
        staged.replace(output)
    print(output)


if __name__ == "__main__":
    main()
