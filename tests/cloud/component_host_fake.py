"""Process adapter used only by component-release integration tests."""
import json
import os
from pathlib import Path
import shutil
import sys

name=sys.argv[1];args=sys.argv[2:]
state_path=Path(os.environ['AIQL_COMPONENT_FAKE_STATE'])
state=json.loads(state_path.read_text())
state['calls'].append([name,*args])
root=Path(os.environ['AIQL_COMPONENT_FAKE_ROOT'])
repository=Path(os.environ['AIQL_COMPONENT_FAKE_REPOSITORY'])

def done(code=0,value=''):
    state_path.write_text(json.dumps(state))
    if value:print(value)
    raise SystemExit(code)

def container(image,status='created'):
    return {'image':image,'state':status,'healthy':image not in state['bad_images'],'id':'container-'+str(len(state['calls']))}

if name=='docker':
    if args[:2]==['image','inspect']:
        image=args[-1];kind=state['image_kinds'].get(image,'')
        if '--format' not in args:done(value=json.dumps([{'Id':image.split('@')[-1],'RepoDigests':[image]}]))
        done(value=image.split('@')[-1] if '{{.Id}}' in args else kind)
    action=args[0]
    if action=='ps':
        selected=next(a.split('name=^/',1)[1].rstrip('$') for a in args if a.startswith('name=^/'))
        if 'status=running' in args and state['containers'].get(selected,{}).get('state')!='running':done()
        done(value=selected if selected in state['containers'] else '')
    if action=='pull':done(1 if args[1] in state.get('pull_failures',[]) else 0)
    if action=='inspect':
        item=state['containers'].get(args[-1])
        if item is None:done(1)
        if '--format' not in args:
            done(value=json.dumps([{'Image':item['image'].split('@')[-1],'HostConfig':{'NetworkMode':'none','ReadonlyRootfs':True,'Privileged':False},'Mounts':item.get('mounts',[])}]))
        fmt=args[args.index('--format')+1]
        if 'StartedAt' in fmt:done(value=item['id']+' '+item['image']+' original-start')
        if '.State.Health' in fmt:done(value=item['state']+' '+('healthy' if item['healthy'] else 'unhealthy'))
        if '.Config.Image' in fmt:done(value=item['image'])
        if '.State.ExitCode' in fmt:done(value=str(item.get('exit_code',0)))
        if '.Image' in fmt:done(value=item['image'].split('@')[-1])
        done(value=item['state'])
    if action=='create':
        target=args[args.index('--name')+1];image=next((a for a in args if a in state['image_kinds']),args[-1])
        state['containers'][target]=container(image)
        if target.startswith(('aiql-trial-candidate-','aiql-trial-finalize-')):
            item=state['containers'][target];item['output']=args[args.index('--output')+1] if '--output' in args else '';item['mounts']=[]
            for index,arg in enumerate(args):
                if arg!='--mount':continue
                fields=dict(part.split('=',1) if '=' in part else (part,True) for part in args[index+1].split(','))
                item['mounts'].append({'Type':'bind','Source':fields['source'],'Destination':fields['target'],'RW':not fields.get('readonly',False)})
        done(value=target)
    if action in ('start','stop','rm'):
        target=args[-1]
        if target in ('aiql-operational','aiql-paper','aiql-live'):
            done(99,'attempted protected container mutation')
        if action=='rm':state['containers'].pop(target,None)
        elif target in state['containers']:state['containers'][target]['state']='running' if action=='start' else 'exited'
        if action=='start' and target.startswith('aiql-trial-candidate-'):
            item=state['containers'][target];item['state']='exited';item['exit_code']=1 if state.get('candidate_failed') else 0
            qa=next(m['Source'] for m in item['mounts'] if m['Destination']=='/opt/aiql/workspace/qa')
            result=Path(qa)/item['output'].removeprefix('workspace/qa/')
            result.parent.mkdir(parents=True,exist_ok=True)
            (result.parent/'candidate-results.json').write_text(json.dumps({'execution_scope':'candidate_isolated','status':'fixture_only'}))
        if action=='start' and target.startswith('aiql-trial-finalize-'):
            item=state['containers'][target];item['state']='exited';item['exit_code']=0
            if state.get('malicious_finalize'):
                writable=next(m for m in item['mounts'] if m['RW'])
                attack=Path(writable['Source'])/'finalized.pending.json'
                attack.symlink_to(root/'usr/local/bin/aiql-host')
                state['symlink_attack_created']=True
            done(value=json.dumps({'status':'ok','data':{'state':'candidate_verified','timers_activated':False}}))
        done()
    if action=='cp':
        source,target=args[1:3];destination=Path(target)
        if 'aiql-dashboard-paper-run' in source or 'aiql-dashboard.service' in source:
            destination.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(repository/'deploy/host'/source.rsplit('/',1)[-1],destination)
        done()
    if action=='exec':
        done(0 if state['containers'][args[1]]['healthy'] else 1)
    done(97,'unsupported docker call')
elif name=='systemctl':
    action=args[0]
    if action=='is-enabled':done(0 if state['dashboard_enabled'] else 1,'' if '--quiet' in args else ('enabled' if state['dashboard_enabled'] else 'disabled'))
    if action=='is-active':done(0 if 'aiql-dashboard-paper' in state['containers'] else 3)
    if action=='show':
        if args[1]=='aiql-dashboard.service':done(value='active' if 'aiql-dashboard-paper' in state['containers'] else 'inactive')
        if args[1]=='aiql-host-broker.service':done(value='MainPID=101\nActiveEnterTimestampMonotonic=111')
        enabled=args[1].startswith('aiql-agent-paper-')
        done(value='UnitFileState='+('enabled' if enabled else 'disabled')+'\nActiveState='+('active' if enabled else 'inactive'))
    if action in ('stop','restart','enable','disable') and args[1]!='aiql-dashboard.service':done(99,'attempted protected service mutation')
    if action in ('enable','disable'):state['dashboard_enabled']=action=='enable'
    if action=='stop':
        if state.get('fail_stop'):done(1)
        state['containers'].pop('aiql-dashboard-paper',None)
    if action=='restart':
        pointer=root/'srv/aiql/deployments/dashboard.current'
        image=pointer.read_text().strip() if pointer.exists() else state['original_dashboard']
        state['containers']['aiql-dashboard-paper']=container(image,'running')
    done()
elif name=='curl':
    item=state['containers'].get('aiql-dashboard-paper',{})
    done(0 if item.get('healthy') and item.get('state')=='running' else 1,json.dumps({'status':'ok','mode':'paper','read_only':True}))
elif name=='install':
    filtered=[];i=0
    while i<len(args):
        if args[i] in ('-o','-g','-m'):i+=2
        else:filtered.append(args[i]);i+=1
    if '-d' in filtered:
        for item in filtered:
            if not item.startswith('-'):Path(item).mkdir(parents=True,exist_ok=True)
    else:
        destination=Path(filtered[-1]);destination.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(filtered[-2],destination)
        if state.get('fail_restore') and Path(filtered[-2]).name=='runner':done(1)
    done()
elif name=='aws':
    content=state.get('provider_raw') if 'paper-controls/terminal.json' in args else json.dumps(state.get('finalize_request',state.get('candidate_request',{})))
    if 'candidate_request' in state and args[:2]==['s3api','head-object']:done(value=str(len(content.encode())))
    if 'candidate_request' in state and args[:2]==['s3api','get-object']:
        Path(args[-1]).write_text(content);done()
    done(1)  # Optional FinMind injection unavailable; never a real secret.
elif name=='python3' and any('paper_configuration.py' in arg for arg in args):done()
elif name=='python3':done(value=json.dumps({'instance_id':'i-test','command_id':'12345678-1234-1234-1234-123456789abc'}))
elif name in ('chown','flock','sleep'):done()
done(98,'unsupported adapter')
