"""Pinned eight-layer physical construction; no implicit six-layer fallback."""
import hashlib,json,re
from pathlib import Path

DIRECTORY=Path(__file__).resolve().parent/'inputs'
FACTS=DIRECTORY/'JLC08161H-3313.facts.json'
SNIPPET=DIRECTORY/'JLC08161H-3313.stackup.sexpr'
EXPECTED_FACTS='5fb33f2df9cc8e57f382c01561876918e94c5903c16b32366ac1b3bc529afcca'
EXPECTED_SNIPPET='47452764b6f324e3268a15fa16abb6e02a26af5ed4ef67faa169fa1a6bbcbeea'
sha=lambda path:hashlib.sha256(Path(path).read_bytes()).hexdigest()

def facts():
    assert sha(FACTS)==EXPECTED_FACTS and sha(SNIPPET)==EXPECTED_SNIPPET, 'Stackup provenance changed'
    value=json.loads(FACTS.read_text())
    assert value['stackup_code']=='JLC08161H-3313'
    assert value['preferred_roles']==['SIG','GND','SIG','GND','POWER','SIG','GND','SIG']
    return value

def signature(text):
    """Parse relevant saved KiCad stackup physics, including every sublayer."""
    tokens=re.findall(r'"(?:\\.|[^"\\])*"|[()]|[^\s()]+',text)
    index=0
    def item():
        nonlocal index
        token=tokens[index];index+=1
        if token!='(':return json.loads(token) if token.startswith('"') else token
        node=[]
        while tokens[index]!=')':node.append(item())
        index+=1
        return node
    tree=item();assert index==len(tokens) and tree[0]=='stackup'
    layers=[]
    for node in tree[1:]:
        if not isinstance(node,list) or node[0]!='layer':continue
        name=node[1]
        if name not in ('F.Cu','B.Cu') and not re.fullmatch(r'In\d+\.Cu|dielectric \d+',name):continue
        kind=next(x[1] for x in node[2:] if isinstance(x,list) and x[0]=='type')
        parts=[{}]
        for field in node[2:]:
            if field=='addsublayer':parts.append({})
            elif isinstance(field,list) and field[0] in ('thickness','epsilon_r','loss_tangent'):
                parts[-1][field[0]]=float(field[1])
        layers.append(dict(name=name,kind=kind,parts=parts))
    return layers

def validate(metadata):
    data=facts();actual=signature(metadata['saved_stackup_block']);expected=signature(SNIPPET.read_text())
    assert actual==expected, 'Native stackup differs from the pinned eight-layer JLC08161H-3313 construction'
    assert [x['name'] for x in metadata['copper_layers']]==[x['kicad_layer'] for x in data['copper_layers']], 'Copper layer map mismatch'
    return dict(status='PINNED_EIGHT_LAYER_CONSTRUCTION_MATCH',stackup_code=data['stackup_code'],
                facts=str(FACTS),facts_sha256=EXPECTED_FACTS,snippet=str(SNIPPET),snippet_sha256=EXPECTED_SNIPPET,
                saved_native_stackup_sha256=hashlib.sha256(metadata['saved_stackup_block'].encode()).hexdigest(),
                physical_signature=actual,preferred_roles=data['preferred_roles'],
                published_finished_thickness_nominal_mm=data['published_finished_thickness_nominal_mm'],
                published_finished_thickness_tolerance_percent=10,
                copper_plus_dielectric_sum_mm=data['published_copper_plus_dielectric_sum_mm'])

def line_config(layer):
    data=facts();index={x['kicad_layer']:i for i,x in enumerate(data['copper_layers'])}
    choices={'F.Cu':('In1.Cu',0,False),'In2.Cu':('In1.Cu',1,True),
             'In5.Cu':('In6.Cu',5,True),'B.Cu':('In6.Cu',6,False)}
    assert layer in choices, 'Signal on unsupported ground/power layer: '+layer
    reference,gap_index,embedded=choices[layer];gap=data['dielectric_gaps_top_to_bottom'][gap_index]
    assert len(gap['sublayers'])==1
    return dict(reference_plane=reference,h=gap['thickness_mm'],
                t=data['copper_layers'][index[layer]]['thickness_mm'],
                er=gap['sublayers'][0]['epsilon_r'],embedded=embedded)

def source_files():return [Path(__file__).resolve(),FACTS,SNIPPET]
