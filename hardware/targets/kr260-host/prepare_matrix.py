"""Stage Sherry host sources or verify that an existing native build still matches."""
import argparse
import json
from pathlib import Path
import matrix_smoke


def prepare(directory):
    manifest = directory / 'input/prepare-manifest.json'
    if not directory.exists() or not any(directory.iterdir()):
        matrix_smoke.stage(directory)
        return
    if not manifest.is_file():
        raise ValueError(f'Choose a fresh HOST_RUN, {directory} contains unrelated or incomplete files')
    data = json.loads(manifest.read_text())
    if data.get('profile') not in ('first-silicon-matrix-25mhz', 'profile2-rev3-matrix-25mhz'):
        raise ValueError('Choose a fresh HOST_RUN for the Profile-2 Rev 3 host image')
    for root, mapping in [(matrix_smoke.ROOT, data['sources']), (manifest.parent, data['generated'])]:
        for name, expected in mapping.items():
            if matrix_smoke.prototype.sha(root / name) != expected:
                raise ValueError(f'{name} changed. Use a fresh HOST_RUN to preserve prior implementation evidence.')
    vectors = json.loads((directory / 'vectors.json').read_text())
    if [tuple(row) for row in vectors] != matrix_smoke.vectors():
        raise ValueError('Current model differs from the saved host stimulus')
    print(f'Verified {directory}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, required=True)
    prepare(parser.parse_args().directory.resolve())
