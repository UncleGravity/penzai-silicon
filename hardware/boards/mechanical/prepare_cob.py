"""Export the pinned Run 2 CoB body and its eight fitted underside capacitors."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

import pcbnew as pcb
import wx


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--board', type=Path, required=True)
    parser.add_argument('--directory', type=Path, required=True)
    args = parser.parse_args()
    board = args.board.resolve()
    out = args.directory.resolve()
    manifest = Path(__file__).resolve().parents[1] / 'shared/references/cob/manifest.json'
    digest = hashlib.sha256(board.read_bytes()).hexdigest()
    if digest != json.loads(manifest.read_text())['board_source']['sha256']:
        raise ValueError('CoB board differs from the pinned Run 2 1x0p5 input')
    wx.Log.EnableLogging(False)
    app = wx.App(False)
    layout = pcb.LoadBoard(str(board))
    rows = [{'ref': f.GetReference(), 'xy': [pcb.ToMM(f.GetPosition().x), pcb.ToMM(f.GetPosition().y)],
             'side': 'B' if f.IsFlipped() else 'F', 'dnp': f.IsDNP()} for f in layout.GetFootprints()]
    capacitors = sorted(r['ref'] for r in rows if r['ref'].startswith('C') and r['side'] == 'B' and not r['dnp'])
    if len(capacitors) != 8:
        raise ValueError('Unexpected CoB underside population')
    out.mkdir(parents=True, exist_ok=True)
    for name, flags in [('cob-native-board', ['--board-only']),
                        ('cob-native-capacitors', ['--no-board-body', '--no-dnp', '--component-filter', ','.join(capacitors)])]:
        cmd = [os.environ.get('KICAD_CLI', 'kicad-cli'), 'pcb', 'export', 'step', '--force', *flags,
               '--output', out / (name + '.step'), board]
        with (out / (name + '.log')).open('w') as log:
            subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, check=True)
    (out / 'cob-native-population.json').write_text(json.dumps({
        'source': str(board), 'sha256': digest, 'footprints': rows
    }, indent=2) + '\n')


if __name__ == '__main__':
    main()
