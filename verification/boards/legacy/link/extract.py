#!/usr/bin/env python3
"""Fresh native PCB graphs for every synchronous link stage; never writes CAD."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

if not __debug__:
    print('Run without -O: native topology assertions are required.',file=sys.stderr)
    raise SystemExit(2)

from measure import ROOT, HERE, sha, save, checked_hashes
import geometry
import stackup

FORWARD = [f'h2c_data[{i}]' for i in range(32)] + ['h2c_valid', 'c2h_ready']
RETURNS = ['h2c_ready', 'c2h_valid'] + [f'c2h_data[{i}]' for i in range(8)]


def inventory(board):
    nets, pads, footprints = {}, {}, {}
    for footprint in board.GetFootprints():
        ref = footprint.GetReference()
        footprints[ref] = dict(value=footprint.GetValue(), footprint=footprint.GetFPIDAsString())
        for pad in footprint.Pads():
            record = dict(name=ref+'.'+pad.GetNumber(), ref=ref, pin=pad.GetNumber(), value=footprint.GetValue(), net=pad.GetNetname())
            nets.setdefault(pad.GetNetname(), []).append(record)
            pads[record['name']] = record
    return nets, pads, footprints


def checked_graphs(path, roles, retained_mesh_nets=()):
    metadata, graphs = geometry.native(path, roles, retained_mesh_nets)
    thickness = {n:float(v) for n,v in re.findall(r'\(layer "([^"]+)"\s+\(type "copper"\)\s+\(thickness ([0-9.]+)\)', metadata['saved_stackup_block'])}
    for net, graph in graphs.items():
        assert graph['native_graph_validated'] and graph['raw']['native_all_items_connected'], net
        assert graph['cycle_rank'] == len(graph.get('allowed_local_cycles', [])), net
        assert all(c.get('native_overlapping_parallel_vias') or c.get('retained_native_short_loop') or (net in retained_mesh_nets and c.get('retained_native_mesh')) for c in graph.get('allowed_local_cycles', [])), net
        ids = [i for edge in graph['reduced_edges'] for i in edge['edge_ids']]
        assert sorted(ids) == sorted(e['id'] for e in graph['edges']) and len(ids)==len(set(ids)), net
        distributed = sum(e['length_mm'] for e in graph['reduced_edges'] if e['kind']=='trace')
        contact = sum(p['collapsed_drawn_trace_mm'] for p in graph['contact_patches'])
        assert abs(distributed+contact-graph['drawn_trace_mm']) < 1e-5, net
        graph['copper_thickness_mm'] = {str(r['id']):thickness[r['name']] for r in metadata['copper_layers']}
    return metadata, graphs


def drc(board, output, label):
    report, log = output/(label+'.drc.json'), output/(label+'.drc.log')
    cli = os.environ.get('KICAD_CLI', '/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli')
    command = [cli, 'pcb', 'drc', '--format', 'json', '--all-track-errors', '--severity-all', '--refill-zones', '--output', str(report), str(board)]
    with log.open('w') as stream:
        result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT, timeout=300)
    assert result.returncode==0, str(log)
    data=json.loads(report.read_text())
    assert data['source']==board.name and 'error' in data['included_severities']
    errors=[v for v in data['violations'] if v['severity']=='error']
    assert not errors and not data['unconnected_items'], (label,errors,data['unconnected_items'])
    return dict(errors=0, opens=0, warnings=sum(v['severity']=='warning' for v in data['violations']), report=str(report), report_sha256=sha(report))


def extract(output):
    import wx
    wx.Log.EnableLogging(False)
    app=wx.AppConsole()
    import pcbnew as p
    motherboard=ROOT/'build/boards/fixtures/motherboard/kr260-motherboard.kicad_pcb'
    module=ROOT/'build/boards/fixtures/ecp5-module/ecp5-module.kicad_pcb'
    pinpath=ROOT/'hardware/targets/ecp5-accelerator/constraints/ecp5u25-cabga256-draft.json'
    wiringpath=ROOT/'hardware/targets/kr260-host/pins/interface.json'
    hostpins=wiringpath.with_name('kr260-pins.json')
    files=[motherboard,module,motherboard.with_suffix('.kicad_pro'),module.with_suffix('.kicad_pro'),pinpath,pinpath.with_suffix('.lpf'),wiringpath,hostpins,Path(__file__),Path(geometry.__file__),HERE/'config.json',*stackup.source_files()]
    hashes={str(f):sha(f) for f in files}
    pins=json.loads(pinpath.read_text())['pins']
    assert len(pins)==52 and len({r['signal'] for r in pins})==52
    assert dict(re.findall(r'LOCATE COMP "([^"]+)" SITE "([^"]+)";',pinpath.with_suffix('.lpf').read_text()))=={r['signal']:r['ball'] for r in pins}
    mb=p.LoadBoard(str(motherboard)); mod=p.LoadBoard(str(module))
    nets,pads,footprints=inventory(mb); modnets,modpads,_=inventory(mod)
    module_roles={}; module_status=[]
    for row in pins:
        net=row['signal']; fpga='U1.'+row['ball']; connector='J1.'+str(row['cob_contact'])
        assert modpads[fpga]['net']==net==modpads[connector]['net'] and len(modnets[net])==2
        source,receiver=(connector,fpga) if row['direction']=='input' else(fpga,connector)
        module_roles[net]=dict(source=source,receiver=receiver)
        module_status.append(dict(row,source=source,receiver=receiver,complete=True))
    for ref in ('U1','U2','U8'): assert footprints[ref]['value']=='SN74LVC541A', ref
    for ref in ('U4','U5','U6','U7'): assert footprints[ref]['value']=='SN74LVC245A', ref
    pin_db={(p['header'],p['schematic_contact']): p for p in json.loads(hostpins.read_text())['pins']}
    contacts={r['port']:pin_db[r['header'],r['schematic_contact']]
              for r in json.loads(wiringpath.read_text())}
    config=json.loads((HERE/'config.json').read_text())
    roles={}; forward={}; returns={}; hosts={}; host_returns={}
    def only(rows, predicate):
        selected=[r for r in rows if predicate(r)]
        assert len(selected)==1, selected
        return selected[0]
    def resistor(q): return re.fullmatch(r'R[0-9]+',q['ref'])
    def endpoint(q,prefix):return q['ref'].startswith(prefix)
    # J21.11 is a static FPGA guard. The IRQ buffer ends at U2.16.
    assert 'R80' not in footprints and pads['U2.16']['net'].startswith('unconnected-')
    assert {q['name'] for q in nets['HOST_guard']} == {'J21.11','R126.1'}
    assert pads['R126.2']['net']=='GND' and pads['R126.1']['value']=='2.2k'
    roles['HOST_guard']=dict(source='J21.11',receiver='R126.1')
    shunts={}
    for bit in range(17,20):
        net=f'HOST_h2c_data[{bit}]'
        r,c=f'R{bit+110}',f'C{bit-8}'
        rc=pads[r+'.2']['net']
        assert pads[r+'.1']['net']==net and pads[r+'.1']['value']=='33'
        assert {q['name'] for q in nets[rc]}=={r+'.2',c+'.1'}
        assert pads[c+'.2']['net']=='GND' and pads[c+'.1']['value']=='33p'
        roles[rc]=dict(source=r+'.2',receiver=c+'.1')
        shunts[net]=dict(resistor=r,capacitor=c,net=rc)
    for signal in FORWARD+['link_clk']:
        net='MOD_'+signal
        r=only(nets[net],resistor); assert r['pin']=='2'
        private=pads[r['ref']+'.1']['net']; src=only(nets[private],lambda q:endpoint(q,'U'))
        conn=only(nets[net],lambda q:q['ref']=='J1'); pull=only(nets[net],lambda q:endpoint(q,'RN'))
        roles[private]=dict(source=src['name'],receiver=r['ref']+'.1')
        roles[net]=dict(source=r['name'],receiver=conn['name'],pull_down=pull['name'])
        forward[signal]=dict(private=private,module=net,source=src,series_resistor=r)
        hnet='HOST_'+signal; header=only(nets[hnet],lambda q:endpoint(q,'J')); host=contacts[signal]
        assert header['name']==host['header']+'.'+str(host['schematic_contact'])
        rs=[q for q in nets[hnet] if resistor(q) and q['ref']!=shunts.get(hnet,{}).get('resistor')]
        if rs:
            r,=rs; assert r['pin']=='1'; private=pads[r['ref']+'.2']['net']
            receiver=only(nets[private],lambda q:endpoint(q,'U'));pull=only(nets[private],lambda q:endpoint(q,'RN'))
            roles[hnet]=dict(source=header['name'],receiver=r['name'])
            roles[private]=dict(source=r['ref']+'.2',receiver=receiver['name'],pull_down=pull['name'])
            hosts[signal]=dict(net=hnet,private=private,receiver=receiver,series_resistor=r,host=host)
        else:
            receiver=only(nets[hnet],lambda q:endpoint(q,'U'));pull=only(nets[hnet],lambda q:endpoint(q,'RN'))
            roles[hnet]=dict(source=header['name'],receiver=receiver['name'],pull_down=pull['name'])
            if hnet in shunts:
                roles[hnet]['shunt']=shunts[hnet]['resistor']+'.1'
            hosts[signal]=dict(net=hnet,receiver=receiver,series_resistor=None,host=host)
    for signal in RETURNS:
        net='MOD_'+signal; conn=only(nets[net],lambda q:q['ref']=='J1'); rs=[q for q in nets[net] if resistor(q)]
        if rs:
            r,=rs;assert r['pin']=='1'; private=pads[r['ref']+'.2']['net']
            receiver=only(nets[private],lambda q:endpoint(q,'U'));pull=only(nets[private],lambda q:endpoint(q,'RN'))
            roles[net]=dict(source=conn['name'],receiver=r['name'])
            roles[private]=dict(source=r['ref']+'.2',receiver=receiver['name'],pull_down=pull['name'])
            returns[signal]=dict(module=net,private=private,receiver=receiver,series_resistor=r)
        else:
            receiver=only(nets[net],lambda q:endpoint(q,'U'));pull=only(nets[net],lambda q:endpoint(q,'RN'))
            roles[net]=dict(source=conn['name'],receiver=receiver['name'],pull_down=pull['name'])
            returns[signal]=dict(module=net,receiver=receiver,series_resistor=None)
        hnet='HOST_'+signal; pre,=[n for n in nets if n.endswith('/BUF_'+signal)]
        src=only(nets[pre],lambda q:endpoint(q,'U'));r=only(nets[pre],resistor);header=only(nets[hnet],lambda q:endpoint(q,'J'))
        assert pads[r['ref']+'.2']['net']==hnet and src['value']=='SN74LVC541A'
        assert contacts[signal]['header_family']=='PMOD'
        roles[pre]=dict(source=src['name'],receiver=r['name']); roles[hnet]=dict(source=r['ref']+'.2',receiver=header['name'])
        host_returns[signal]=dict(source=src,resistor=r,header=header,pre_net=pre,host_net=hnet,host=contacts[signal],carrier_rc=config['host_filters'].get(signal))
    assert {s for s,r in hosts.items() if r['host']['header_family']=='RPI_HAT'}=={f'h2c_data[{i}]' for i in range(16,32)}
    output.mkdir(parents=True,exist_ok=True)
    checks={name:drc(path,output,name) for name,path in [('motherboard',motherboard),('module',module)]}
    mm,mg=checked_graphs(module,module_roles); bm,bg=checked_graphs(motherboard,roles)
    checked_hashes(hashes)
    report=dict(status='complete_native_geometry',board_qualified=False,native_kicad_version=p.GetBuildVersion(),motherboard=str(motherboard),motherboard_sha256=sha(motherboard),module=str(module),module_sha256=sha(module),module_metadata=mm,module_graphs=mg,module_stackup=stackup.validate(mm),motherboard_metadata=bm,motherboard_graphs=bg,module_status=module_status,module_pin_map=str(pinpath),forward=forward,returns=returns,hosts=hosts,host_returns=host_returns,shunts=shunts,footprints=footprints,native_validation=checks,source_sha256=hashes)
    save(output/'native.json',report)
    print('Native extraction:',len(mg),'module nets;',len(bg),'motherboard segments; zero opens')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',required=True,type=Path)
    extract(parser.parse_args().output.resolve())
