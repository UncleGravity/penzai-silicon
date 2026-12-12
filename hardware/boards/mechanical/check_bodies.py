#!/usr/bin/env python3
"""Check same-board populated body overlaps in a source-bound assembly review."""
import argparse
import json
from pathlib import Path
import sys
from check_underside import sha, verify_files, write_json


def main():
    global json, Path
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory',type=Path,default=Path(__file__).resolve().parents[3]/'build/boards/mechanical')
    parser.add_argument('--freecad-lib',default='/Applications/FreeCAD.app/Contents/Resources/lib')
    args=parser.parse_args()
    review=args.directory/'review.json'
    assembly=args.directory/'current-assembly.FCStd'
    report=json.loads(review.read_text())
    sources=dict(report['source_sha256'])
    sources.update({str(p.resolve()):sha(p) for p in (review,assembly,Path(__file__))})
    verify_files(sources)
    sys.path.insert(0,args.freecad_lib)
    import FreeCAD as App
    import json
    from pathlib import Path
    doc=App.openDocument(str(assembly.resolve()))
    names=sorted(report['components'])
    checks=[];findings=[]
    for i,a in enumerate(names):
        sa=doc.getObject(a).Shape
        for b in names[i+1:]:
            if a.split('_')[0]!=b.split('_')[0]:continue
            sb=doc.getObject(b).Shape
            if not sa.BoundBox.intersect(sb.BoundBox):continue
            common=sa.common(sb)
            if not common.isNull() and not common.isValid():
                raise ValueError('Invalid intersection result: '+a+' / '+b)
            volume=0. if common.isNull() else common.Volume
            row={'a':a,'b':b,'intersection_mm3':volume}
            checks.append(row)
            if volume>1e-6:findings.append(row)
    verify_files(sources)
    result={'scope':__doc__,'source_sha256':sources,'status':'FINDINGS' if findings else 'PASS_NOMINAL_SCREEN',
            'components':len(names),'broad_phase_candidate_pairs':len(checks),'checks':checks,'findings':findings,
            'limits':['Assigned component models only; no solder, tolerance, handling or maximum-package qualification.',
                      'No same-board intersections are exempted. Manufacturing courtyards remain a separate native DRC check.']}
    write_json(args.directory/'same-board-bodies.json',result)
    print(json.dumps({k:v for k,v in result.items() if k not in ('source_sha256','checks')},indent=2))
    return 1 if findings else 0

if __name__=='__main__':
    sys.exit(main())
