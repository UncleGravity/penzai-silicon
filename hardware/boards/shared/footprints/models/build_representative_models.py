#!/usr/bin/env python3
"""Build representative preview models into build/boards/models; no PCB changes.

Use FreeCAD's bundled Python. The default preserves the accepted library;
--out explicitly selects another output directory.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys

SOURCE = Path(__file__).resolve().parent


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,default=SOURCE.parents[4]/'build/boards/models')
    parser.add_argument('--freecad-lib',type=Path,default=Path(os.environ.get(
        'FREECAD_LIB','/Applications/FreeCAD.app/Contents/Resources/lib')))
    args=parser.parse_args()
    sys.path.insert(0,str(args.freecad_lib))
    import FreeCAD as App
    import Part
    # FreeCAD startup removes some imports from __main__; keep the working
    # bindings local after initialization.
    import hashlib
    import json
    import shutil
    HERE=args.out.resolve()
    HERE.mkdir(parents=True,exist_ok=True)
    V=App.Vector
    models={name: row for name, row in json.loads((SOURCE/'manifest.json').read_text()).items() if row['kind'] == 'unmodified exact manufacturer STEP'}
    for row in models.values():
        original=SOURCE/row['file']
        if not original.is_file():
            parser.error(f'Missing {original.name}. Run make pcb-models PCB_VENDOR_DIR=DIR first.')
        if hashlib.sha256(original.read_bytes()).hexdigest()!=row['sha256']:
            raise ValueError('Pinned manufacturer model changed: '+row['file'])
        if HERE != SOURCE:
            shutil.copy2(original,HERE/row['file'])

    def box(x,y,z,x0=None,y0=None,z0=0):
        return Part.makeBox(x,y,z,V(-x/2 if x0 is None else x0,-y/2 if y0 is None else y0,z0))

    def save(name,shape,kind,sources,notes):
        if not shape.isValid():
            raise ValueError('Invalid model shape: ' + name)
        path=HERE/(name+'.step')
        shape.exportStep(str(path))
        b=shape.BoundBox
        models[name]={'file':path.name,'kind':kind,'sources':sources,'notes':notes,
                      'bounds_mm':[b.XMin,b.XMax,b.YMin,b.YMax,b.ZMin,b.ZMax],
                      'solids':len(shape.Solids),'valid':shape.isValid(),
                      'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}

    # HRO's current land drawing has no accompanying vendor STEP. Model a
    # dimensioned shell/tongue and approximate leads; do not imply exact mating
    # geometry. KiCad model Y is opposite the footprint's drawing Y.
    def capsule(w,h,depth,y0,z0):
        r=h/2
        body=box(w-h,depth,h,x0=-(w-h)/2,y0=y0,z0=z0)
        for x in (-(w-h)/2,(w-h)/2):
            body=body.fuse(Part.makeCylinder(r,depth,V(x,y0,z0+r),V(0,1,0)))
        return body
    shell=capsule(8.94,3.26,7.35,-3.675,0).cut(capsule(8.34,2.55,6.95,-3.68,.355))
    pieces=[shell,box(6.3,4.2,.7,y0=-1.0,z0=1.28),box(7.5,.5,2.4,y0=2.7,z0=.43)]
    for x in (-4.325,4.325):
        for y,length in ((3.19,1.10),(-.99,.80)):
            pieces.append(box(.20,length,1.01,x0=x-.10,y0=y-length/2,z0=-1.01))
    for x in (-3.325,-3.075,-2.525,-2.275,-1.75,-1.25,-.75,-.25,.25,.75,1.25,1.75,2.275,2.525,3.075,3.325):
        pieces.append(box(.20,1.1,.15,x0=x-.10,y0=3.23,z0=0))
    save('HRO_TYPE-C-31-M-12_dimensional',Part.makeCompound(pieces),'simplified dimensioned USB connector model',
         ['../../references/parts/HRO-TYPE-C-31-M-12.pdf'],
         'Nominal8.94 x7.35 x3.26 mm shell with1.01 mm shell stakes. Approximate shell rounding, cavity, tongue and leads; not exact manufacturer CAD or a USB plug mating model. Model Y is opposite footprint Y.')

    # These envelopes intentionally intersect when the real connector is mated.
    # Their specified individual housing heights are not additive because the
    # actual parts interlock. Do not use these solids for a mating collision proof.
    save('HCTL_HC-PBB40C-70DP-0.4V-02_housing_envelope',box(15.52,1.85,1.14),
         'nominal individual housing envelope',
         ['../../references/parts/C19089236.pdf'],
         'Plug nominal15.52 x1.85 x1.14 mm. Housing exterior only; contacts and interlocking cavities omitted. Intentionally overlaps socket envelope in nominal2 mm mated assembly; not a connector seating/collision model.')
    save('HCTL_HC-PBB40C-70DS-0.4V-2.0-02_housing_envelope',box(16.60,2.88,1.90),
         'nominal individual housing envelope',
         ['../../references/parts/C19089262.pdf'],
         'Socket nominal16.60 x2.88 x1.90 mm. Housing exterior only; contacts and interlocking cavities omitted. Intentionally overlaps plug envelope in nominal2 mm mated assembly; not a connector seating/collision model.')
    (HERE/'manifest.json').write_text(json.dumps(models,indent=2)+'\n')
    print(json.dumps({'models':len(models),'all_valid':all(x.get('valid', True) for x in models.values())}))


if __name__ == '__main__':
    main()
