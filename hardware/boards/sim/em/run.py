#!/usr/bin/env python3
"""Prepare small gerber2ems experiments and compare their complex S parameters.

The void fixture is a sensitivity experiment, NOT an extraction of the PCB.
No CAD files are changed. Run --help for the two explicit stages.
"""
import argparse
import bisect
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys

COMMIT = '39d13fc60a6940214a47ffbcf2e164f2c6533b61'
OPENEMS_COMMIT = 'a30587728affa4f8451e13819981899bd8ab6b64'
DEFAULT_OUTPUT = Path(__file__).resolve().parents[4] / 'build/boards/em'


def save(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n')


def gerber(rectangles=(), trace=False):
    """Minimal metric RS-274X; rectangles contain (polarity, x0, y0, x1, y1)."""
    lines = ['G04 Controlled test fixture, not fabrication data*', '%FSLAX46Y46*%',
             '%MOMM*%', '%ADD10C,0.100*%', 'D10*', 'G01*']
    def xy(x, y):
        return f'X{round(x*1e6)}Y{round(y*1e6)}'
    for polarity, x0, y0, x1, y1 in rectangles:
        lines += [f'%LP{polarity}*%', 'G36*', xy(x0,y0)+'D02*', xy(x1,y0)+'D01*',
                  xy(x1,y1)+'D01*', xy(x0,y1)+'D01*', xy(x0,y0)+'D01*', 'G37*']
    if trace:
        lines += ['%LPD*%', xy(.5,3)+'D02*', xy(9.5,3)+'D01*']
    return '\n'.join(lines + ['M02*']) + '\n'


def prepare(repo, output):
    actual = subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'], text=True).strip()
    if actual != COMMIT:
        raise ValueError('Use the pinned gerber2ems checkout: ' + COMMIT)
    if output.exists() and any(output.iterdir()):
        raise ValueError('Output must be empty; preserve prior results in a separate directory')
    output.mkdir(parents=True, exist_ok=True)
    cases = []
    # Keep raster pitch fixed: the upstream full Gerbers exceed Cairo's image
    # dimension limit at 1.25 um before they are cropped to the example ROI.
    for mesh, pitch, interlayers, pixel in [('base',50,4,2.5),('fine',25,6,2.5)]:
        for fixture in ['stub_short','continuous','opening']:
            folder = output / (fixture + '-' + mesh)
            if fixture == 'stub_short':
                shutil.copytree(repo/'examples/stub_short', folder)
                config = json.loads((folder/'simulation.json').read_text())
            else:
                fab = folder/'fab'; fab.mkdir(parents=True)
                (fab/'fixture-F_Cu.gbr').write_text(gerber(trace=True))
                plane = [('D',0,0,10,6)]
                if fixture == 'opening':
                    plane.append(('C',4.15,2,5.85,4))
                (fab/'fixture-In1_Cu.gbr').write_text(gerber(plane))
                (fab/'fixture-Edge_Cuts.gbr').write_text(
                    '%FSLAX46Y46*%\n%MOMM*%\n%ADD10C,0.050*%\nD10*\nG01*\n'
                    'X0Y0D02*\nX10000000Y0D01*\nX10000000Y6000000D01*\n'
                    'X0Y6000000D01*\nX0Y0D01*\nM02*\n')
                (fab/'fixture-PTH.drl').write_text('M48\nMETRIC,TZ\n%\nG90\nM30\n')
                (fab/'fixture-top-pos.csv').write_text('Ref,Val,Package,PosX,PosY,Rot,Side\n'
                    'SP1,Simulation_Port,Simulation_Port,0.5,3,270,top\n'
                    'SP2,Simulation_Port,Simulation_Port,9.5,3,90,top\n')
                save(fab/'stackup.json', {'format_version':'1.0', 'layers':[
                    {'name':'F.Cu','type':'copper','thickness':.0152},
                    {'name':'dielectric 1','type':'core','thickness':.1,'epsilon':4.6},
                    {'name':'In1.Cu','type':'copper','thickness':.0152}]})
                config = {'format_version':'1.2','frequency':{'start':2e8,'stop':4e9},
                          'ports':[dict(width=100,length=1000,impedance=50,layer=0,plane=1,excite=e)
                                   for e in (True,False)],
                          'traces':[{'start':0,'stop':1,'name':'controlled_reference_opening'}]}
            config.update(pixel_size=pixel, max_steps=250000, sim_length=None,
                          grid={'optimal':pitch,'diagonal':pitch,'perpendicular':pitch*4,
                                'max':500,'inter_layers':interlayers})
            save(folder/'simulation.json',config)
            cases.append(folder.name)
    manifest = {'status':'PREPARED_NOT_RUN','gerber2ems_commit':COMMIT,'openems_project_commit':OPENEMS_COMMIT,
                'cases':cases,'experiment':{
                    'trace_width_mm':.1,'trace_length_mm':9,'dielectric_height_mm':.1,'epsilon_r':4.6,
                    'opening_along_trace_mm':1.7,'opening_across_trace_mm':2,
                    'reference':'Module In2-to-In1 dielectric from hardware/docs/stackup-and-rules.json',
                    'scope':'Straight 0.1 mm microstrip with a rectangular opening; continuous plane is the control. Opening length is inspired by the roughly 1.7 mm clock reference gap; width is an assumption.',
                    'limitations':[
                        'Not an extraction of c2h_clk: no BGA package, signal via, surrounding vias, second plane or actual merged-hole contour.',
                        'The actual inner-layer trace is embedded in dielectric; this microstrip surrogate has air above it.',
                        'gerber2ems uses zero-thickness PEC sheets and lossless dielectric here; copper thickness and loss are not modeled.',
                        'Ports are 1 mm straight microstrip sections over intact reference copper, with 50 ohm feed/load resistances.',
                        'A finite region, default MUR boundary and two mesh sizes are screening checks, not EM qualification.']}}
    manifest['input_sha256'] = {str(p.relative_to(output)):hashlib.sha256(p.read_bytes()).hexdigest()
                               for p in sorted(output.rglob('*')) if p.is_file()}
    save(output/'manifest.json',manifest)
    print('Prepared ' + ', '.join(cases))


def read_s(path, vna=False, transmission=False):
    rows = []
    with path.open() as stream:
        reader = csv.DictReader(stream, skipinitialspace=True)
        for row in reader:
            f = float(row['Freq (MHz)' if vna else 'Frequency [MHz]'])
            re_key, im_key = (('re(S11)','im(S11)') if vna else
                              ('re(S1-0)','im(S1-0)') if transmission else ('re(S0-0)','im(S0-0)'))
            s = complex(float(row[re_key]), float(row[im_key]))
            if not all(math.isfinite(x) for x in (f,s.real,s.imag)) or (rows and f<=rows[-1][0]):
                raise ValueError('Invalid S-parameter data: ' + str(path))
            rows.append((f,s))
    if len(rows)<2:
        raise ValueError('Missing S-parameter samples')
    return rows


def compare(a,b):
    """Complex error on the overlapping band, with linear interpolation."""
    bf = [q[0] for q in b]; errors=[]
    for f,s in a:
        if not bf[0] <= f <= bf[-1]: continue
        j = min(max(1,bisect.bisect_left(bf,f)),len(b)-1)
        t = (f-bf[j-1])/(bf[j]-bf[j-1])
        errors.append(abs(s - (b[j-1][1]*(1-t)+b[j][1]*t)))
    if not errors: raise ValueError('No common frequency band')
    return {'samples':len(errors),'complex_max_difference':max(errors),
            'complex_rms_difference':math.sqrt(sum(x*x for x in errors)/len(errors))}


def run(output, cases, timeout):
    manifest=json.loads((output/'manifest.json').read_text())
    for case in cases or manifest['cases']:
        if case not in manifest['cases']: raise ValueError('Unknown case: '+case)
        folder=output/case
        if (folder/'ems').exists() or (folder/'run.json').exists():
            raise ValueError('Refusing to reuse solver outputs: '+case)
        receipt={'command':['gerber2ems','-a'],'started_utc':datetime.now(timezone.utc).isoformat()}
        with (folder/'run.log').open('w') as log:
            process=subprocess.Popen(receipt['command'],cwd=folder,stdout=log,stderr=subprocess.STDOUT,
                                     start_new_session=True)
            try:
                receipt['returncode']=process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                # gerber2ems creates worker processes; terminate the entire
                # private session, not just its Python parent.
                os.killpg(process.pid,signal.SIGTERM)
                try: process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid,signal.SIGKILL)
                    process.wait()
                receipt.update(returncode=None,error='Simulation timeout')
        receipt['finished_utc']=datetime.now(timezone.utc).isoformat()
        receipt['output_sha256']={str(p.relative_to(folder)):hashlib.sha256(p.read_bytes()).hexdigest()
                                 for p in folder.glob('ems/simulation/*.csv')}
        receipt['log_sha256']=hashlib.sha256((folder/'run.log').read_bytes()).hexdigest()
        save(folder/'run.json',receipt)
        print(case+': '+str(receipt['returncode']),flush=True)
        if receipt['returncode']!=0: raise RuntimeError('Solver failed: '+case)


def voltage_waves(voltage,current,reference=50):
    return (voltage+reference*current)/2,(voltage-reference*current)/2


def normalize(output):
    """Use saved U/I probes with an explicit real 50 ohm wave reference.

    Upstream gerber2ems CalcPort omits ref_impedance: openEMS then derives a
    frequency-dependent modal impedance. Feed_R=50 alone does not set Z_ref.
    No field simulation is repeated or upstream output overwritten here.
    """
    import numpy as np
    from openEMS.ports import UI_data
    for case in json.loads((output/'manifest.json').read_text())['cases']:
        folder=output/case
        receipt=json.loads((folder/'run.json').read_text())
        if receipt['returncode']!=0: raise ValueError('Unsuccessful solver run: '+case)
        band=json.loads((folder/'simulation.json').read_text())['frequency']
        freq=np.linspace(band['start'],band['stop'],1001)
        probes=folder/'ems/simulation/0'; waves=[]
        for port in (0,1):
            voltage=UI_data([f'port_ut_{port}B'],str(probes),freq).ui_f_val[0]
            currents=UI_data([f'port_it_{port}A',f'port_it_{port}B'],str(probes),freq).ui_f_val
            current=.5*(currents[0]+currents[1])
            waves.append(voltage_waves(voltage,current))
        if np.any(abs(waves[0][0])<1e-30): raise ValueError('No incident wave: '+case)
        s11=waves[0][1]/waves[0][0]; s21=waves[1][1]/waves[0][0]
        path=folder/'normalized-50ohm.csv'
        np.savetxt(path,np.column_stack([freq/1e6,s11.real,s21.real,s11.imag,s21.imag]),delimiter=',',
                   header='Frequency [MHz],re(S0-0),re(S1-0),im(S0-0),im(S1-0)',comments='')
        save(folder/'normalization.json',{'reference_ohm':50,
             'formula':'a=(V+50I)/2; b=(V-50I)/2; S11=b0/a0; S21=b1/a0; currents enter the network',
             'method':'openEMS UI_data Fourier transform, middle voltage probe and mean of two current probes',
             'max_load_incident_relative_to_source':float(np.max(abs(waves[1][0]/waves[0][0]))),
             'limitation':'Single excitation gives loaded wave ratios. A nonzero incident wave at the receiving measurement plane prevents exact two-port S extraction; excite both ports and solve the wave matrix for that.',
             'probe_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in probes.glob('port_*')},
             'output_sha256':hashlib.sha256(path.read_bytes()).hexdigest()})


def analyze(output):
    manifest = json.loads((output/'manifest.json').read_text())
    changed = [name for name,digest in manifest['input_sha256'].items()
               if hashlib.sha256((output/name).read_bytes()).hexdigest()!=digest]
    if changed: raise ValueError('Prepared inputs changed: ' + ', '.join(changed))
    report = {'status':'EXPLORATORY_NOT_BOARD_QUALIFICATION','comparisons':{},
              'limitations':manifest['experiment']['limitations']}
    data={}; transmission={}; report['solver_runs']={}
    for case in manifest['cases']:
        normalized=output/case/'normalized-50ohm.csv'
        norm=json.loads((output/case/'normalization.json').read_text())
        if norm['reference_ohm']!=50 or hashlib.sha256(normalized.read_bytes()).hexdigest()!=norm['output_sha256']:
            raise ValueError('Missing or changed 50 ohm normalization: '+case)
        for name,digest in norm['probe_sha256'].items():
            if hashlib.sha256((output/case/'ems/simulation/0'/name).read_bytes()).hexdigest()!=digest:
                raise ValueError('Changed field probe data: '+case)
        data[case]=read_s(normalized)
        transmission[case]=read_s(normalized,transmission=True)
        config=json.loads((output/case/'simulation.json').read_text())
        frequencies=[p[0] for p in data[case]]
        if (len(frequencies)!=1001 or abs(frequencies[0]*1e6-config['frequency']['start'])>1 or
                abs(frequencies[-1]*1e6-config['frequency']['stop'])>1):
            raise ValueError('Incomplete frequency sweep: '+case)
        # Check an actual complete solver run, not merely partial/stale CSV data.
        log=(output/case/'run.log').read_text()
        receipt=json.loads((output/case/'run.json').read_text())
        if receipt['returncode']!=0 or not receipt['output_sha256']:
            raise ValueError('Unsuccessful solver invocation: '+case)
        for name,digest in receipt['output_sha256'].items():
            if hashlib.sha256((output/case/name).read_bytes()).hexdigest()!=digest:
                raise ValueError('Changed solver output: '+case)
        if hashlib.sha256((output/case/'run.log').read_bytes()).hexdigest()!=receipt['log_sha256']:
            raise ValueError('Changed solver log: '+case)
        steps=re.findall(r'Time for (\d+) iterations with',log)
        energies=re.findall(r'Energy:.*?\(([-+\d. ]+)dB\)',log)
        if not steps or not energies:
            raise ValueError('No solver completion record: '+case)
        limit=config['max_steps']
        report['solver_runs'][case]={'timesteps':int(steps[-1]),'step_limit':limit,
             'last_logged_energy_db':float(energies[-1]),'reached_step_limit':int(steps[-1])>=limit,
             'max_load_incident_relative_to_source':norm['max_load_incident_relative_to_source']}
    for fixture in ['stub_short','continuous','opening']:
        report['comparisons'][fixture+'_mesh_s11']=compare(data[fixture+'-fine'],data[fixture+'-base'])
        report['comparisons'][fixture+'_mesh_s21']=compare(transmission[fixture+'-fine'],transmission[fixture+'-base'])
    vna=read_s(output/'stub_short-fine/vna.csv',True)
    report['comparisons']['upstream_vna']=compare(vna,data['stub_short-fine'])
    report['reference_ohm']=50
    report['vna_note']='Explicit 50 ohm waves. Upstream measurement-plane/deembedding uncertainty is unresolved.'
    report['wave_ratio_note']='Reported S11/S21 columns are single-excitation loaded wave ratios. Receiving-port incident wave is reported; exact two-port matrix extraction remains open.'
    for mesh in ['base','fine']:
        report['comparisons']['opening_vs_continuous_'+mesh+'_s11']=compare(data['opening-'+mesh],data['continuous-'+mesh])
        report['comparisons']['opening_vs_continuous_'+mesh+'_s21']=compare(transmission['opening-'+mesh],transmission['continuous-'+mesh])
    if any(r['reached_step_limit'] or r['last_logged_energy_db'] > -50 for r in report['solver_runs'].values()):
        report['status']='INCOMPLETE_DECAY_OR_MAX_STEPS'
    save(output/'report.json',report)
    print(json.dumps(report,indent=2))
    return 1 if report['status'].startswith('INCOMPLETE') else 0


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',choices=['prepare','run','normalize','analyze'])
    parser.add_argument('--checkout',type=Path,help='Pinned official gerber2ems repository (prepare)')
    parser.add_argument('--output',type=Path,default=DEFAULT_OUTPUT)
    parser.add_argument('--cases',nargs='+',help='Selected prepared cases to run')
    parser.add_argument('--timeout',type=int,default=900)
    args=parser.parse_args()
    if args.stage=='prepare':
        if not args.checkout: parser.error('prepare requires --checkout')
        prepare(args.checkout,args.output)
    elif args.stage=='run': run(args.output,args.cases,args.timeout)
    elif args.stage=='normalize': normalize(args.output)
    else: return analyze(args.output)


if __name__=='__main__':
    sys.exit(main())
