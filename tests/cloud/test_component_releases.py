"""Contracts of independently built and deployed components."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import yaml
from tests.cloud.test_deployment_contract import CloudFormationLoader

ROOT=Path(__file__).resolve().parents[2]

class ComponentReleaseContracts(unittest.TestCase):
    def test_portfolio_release_checks_host_before_build_and_prepares_before_migration(self):
        raw=(ROOT/'.github/workflows/paper-release.yml').read_text(encoding='utf-8')
        workflow=yaml.load(raw,Loader=CloudFormationLoader)
        triggers=workflow.get('on',workflow.get(True))
        self.assertEqual(set(triggers),{'workflow_dispatch'})
        jobs=workflow['jobs']
        self.assertIn('test "$GITHUB_SHA" = "$EXPECTED_SHA"',str(jobs['source']['steps']))
        self.assertIn('prepare-host-control.py',str(jobs['source']['steps']))
        self.assertEqual(jobs['host']['with']['action'],'status')
        self.assertEqual(jobs['host']['with']['expected_host_bundle_sha256'],'${{ needs.source.outputs.host_bundle_sha256 }}')
        self.assertEqual(set(jobs['build']['needs']),{'check','host'})
        self.assertEqual(jobs['build']['with'],{'component':'runtime'})
        self.assertEqual(jobs['prepare']['with']['action'],'paper-daily-prepare')
        self.assertEqual(jobs['prepare']['with']['request'],'${{ needs.request.outputs.encoded }}')
        self.assertEqual(jobs['migrate']['needs'],'prepare')
        self.assertEqual(jobs['migrate']['with'],{'action':'paper-daily-migrate','object_key':'${{ inputs.release_id }}'})
        self.assertEqual(set(jobs['observe']['needs']),{'source','prepare','migrate'})
        self.assertIn('always()',jobs['observe']['if'])
        self.assertEqual(jobs['observe']['with']['action'],'status')
        self.assertNotIn('cloud-deploy.yml',raw)
        self.assertNotIn('ssm send-command',raw)

    def test_reused_operations_preserve_ssm_defaults_and_validate_daily_receipts(self):
        raw=(ROOT/'.github/workflows/cloud-operations.yml').read_text(encoding='utf-8')
        workflow=yaml.load(raw,Loader=CloudFormationLoader)
        triggers=workflow.get('on',workflow.get(True))
        call=triggers['workflow_call']['inputs']
        dispatch=triggers['workflow_dispatch']['inputs']
        for name in ('request','selection_mode','strategy','trial_date','environment','lines','relative_path','object_key'):
            self.assertEqual(call[name]['default'],dispatch[name].get('default',''),name)
        self.assertIn('paper-daily-prepare',dispatch['action']['options'])
        self.assertIn('paper-daily-migrate',dispatch['action']['options'])
        operation=raw.split('- name: Run fixed SSM operation',1)[1]
        for evidence in ('host-control bundle_sha256=','portfolio_candidate_prepared','portfolio_paper_configured',
                         '.timers_enabled_active == true','.runtime_started == "not_observed"',
                         '.full_cycle_completed == "not_observed"','.live_effect == "none"'):
            self.assertIn(evidence,operation)

    def test_build_does_not_deploy_and_selects_one_component(self):
        raw=(ROOT/'.github/workflows/cloud-runtime.yml').read_text(encoding='utf-8')
        workflow=yaml.load(raw,Loader=CloudFormationLoader)
        trigger=workflow.get('on',workflow.get(True))['workflow_dispatch']
        self.assertEqual(trigger['inputs']['component']['options'],['runtime','dashboard','host-control'])
        self.assertNotIn('ssm send-command',raw)
        self.assertNotIn('AWS_INSTANCE_ID',raw)
        published=[step for job in workflow['jobs'].values() for step in job['steps'] if str(step.get('uses','')).startswith('docker/build-push-action@') and step.get('with',{}).get('push') is True]
        self.assertEqual(len(published),1)
        build=published[0]
        self.assertEqual(build['with']['target'],'${{ inputs.component }}')

    def test_paused_migration_receipt_keeps_release_and_terminal_guards(self):
        workflow = yaml.load((ROOT / '.github/workflows/cloud-operations.yml').read_text(encoding='utf-8'), Loader=CloudFormationLoader)
        operation = next(step['run'] for step in workflow['jobs']['run-bounded-operation']['steps']
                         if step.get('name') == 'Run fixed SSM operation')
        validation = operation[operation.index('elif test "$ACTION" = paper-daily-migrate; then'):
                               operation.index('if test -n "${EXPECTED_HOST_BUNDLE_SHA256:-}"')]
        bash = str(Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'Git/bin/bash.exe') if os.name == 'nt' else (shutil.which('bash') or 'bash')
        receipt = {'status': 'portfolio_paper_configured', 'release_id': 'fixture-release',
                   'image_digest': 'fixture@sha256:' + 'a' * 64, 'timers_enabled_active': True,
                   'runtime_started': 'not_observed', 'full_cycle_completed': 'not_observed', 'live_effect': 'none'}
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / 'receipt.sh'
            with script.open('w', encoding='utf-8', newline='\n') as stream:
                stream.write('set -euo pipefail\nif false; then :;\n' + validation)
            for suffix in ('', '/paused-repair-2026-10-06', '/paused-night-repair-2026-10-06'):
                for changed, succeeds in (({}, True), ({'release_id': 'different-release'}, False),
                                          ({'timers_enabled_active': False}, False), ({'live_effect': 'unknown'}, False)):
                    with self.subTest(suffix=suffix, changed=changed):
                        environment = {key: value for key, value in os.environ.items()
                                       if key.upper() in ('PATH', 'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP')}
                        environment.update(ACTION='paper-daily-migrate', OBJECT_KEY='fixture-release' + suffix,
                                           GITHUB_STEP_SUMMARY=(Path(folder) / 'summary').as_posix(),
                                           result=json.dumps({'stdout': json.dumps({**receipt, **changed}) + '\n'}))
                        checked = subprocess.run([bash, script.as_posix()], env=environment,
                                                 capture_output=True, text=True, timeout=10)
                        self.assertEqual(checked.returncode == 0, succeeds, checked.stderr)

    def test_deploy_accepts_an_existing_digest_and_has_no_build(self):
        raw=(ROOT/'.github/workflows/cloud-deploy.yml').read_text(encoding='utf-8')
        workflow=yaml.load(raw,Loader=CloudFormationLoader)
        inputs=workflow.get('on',workflow.get(True))['workflow_dispatch']['inputs']
        self.assertEqual(inputs['target']['options'],['development','dashboard','paper'])
        self.assertTrue(inputs['image_digest']['required'])
        self.assertNotIn('docker/build-push-action',raw)
        self.assertIn('response_code',raw)

    def test_dashboard_is_not_a_dependency_of_the_runtime_build(self):
        raw=(ROOT/'deploy/container/Dockerfile').read_text(encoding='utf-8')
        stages={};current=None
        for line in raw.splitlines():
            if line.startswith('FROM '):
                current=line.rsplit(' AS ',1)[-1];stages[current]=[]
            if current:stages[current].append(line)
        self.assertIn('runtime',stages);self.assertIn('dashboard',stages)
        runtime='\n'.join(stages['runtime'])
        go='\n'.join(stages['runtime-go-build'])
        self.assertNotIn('dashboard',go)
        self.assertNotIn('--from=dashboard',runtime)
        dashboard='\n'.join(stages['dashboard'])
        self.assertNotIn('COPY --chown=aiql:aiql tools',dashboard)
        self.assertNotIn('codex',dashboard)

    def test_formal_release_target_is_closed_and_keeps_live_out(self):
        template=yaml.load((ROOT/'deploy/aws/template.yaml').read_text(encoding='utf-8'),Loader=CloudFormationLoader)
        content=template['Resources']['RuntimeReleaseDocument']['Properties']['Content']
        self.assertEqual(content['parameters']['Target']['allowedValues'],['development','dashboard','paper'])
        self.assertNotIn('default',content['parameters']['Target'])
        commands=str(content['mainSteps'])
        self.assertIn('release-development',commands);self.assertIn('release-dashboard',commands)
        self.assertNotIn('stage-live',commands)
        dashboard=(ROOT/'deploy/host/aiql-dashboard-paper-run').read_text(encoding='utf-8')
        self.assertIn('/srv/aiql/deployments/dashboard.current',dashboard)
        self.assertNotIn('/srv/aiql/deployments/paper.current',dashboard)
        self.assertIn('target=/var/lib/aiql,readonly',dashboard)


class ComponentHostIntegration(unittest.TestCase):
    def run_release(self,target,failed=False,cold=False,restore_failure=False,first_install=False,stop_failure=False):
        script=(ROOT/'deploy/host/aiql-host').read_text(encoding='utf-8')
        bash=str(Path(r'C:\Program Files\Git\bin\bash.exe')) if os.name=='nt' else shutil.which('bash')
        self.assertTrue(bash,'bash is required')
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);image_base='111111111111.dkr.ecr.ap-east-2.amazonaws.com/ai-quant-lab-runtime@sha256:'
            old=image_base+'a'*64;new=image_base+'b'*64
            for relative in ('srv/aiql/deployments','srv/aiql/development/runtime','srv/aiql/paper/runtime','usr/local/bin','etc/systemd/system','etc/aiql','bin'):(root/relative).mkdir(parents=True,exist_ok=True)
            (root/'etc/aiql/host-control.conf').write_text('REGION=ap-east-2\nPROJECT_NAME=ai-quant-lab\nARTIFACT_BUCKET=test-bucket\nALERT_TOPIC=test-topic\nCONTROL_BUNDLE_SHA256=fixture\n')
            for name in ('paper','development','dashboard'):(root/'srv/aiql/deployments'/f'{name}.current').write_text(old+'\n')
            (root/'srv/aiql/development/runtime/runtime.sqlite3').write_text('fixture')
            (root/'srv/aiql/paper/runtime/agent-paper-runtime-context.json').write_text('{"task_id":"original"}')
            (root/'usr/local/bin/aiql-dashboard-paper-run').write_text('old-runner')
            (root/'etc/systemd/system/aiql-dashboard.service').write_text('old-unit')
            state={'calls':[],'bad_images':[new] if failed else [],'image_kinds':{old:'runtime',new:'dashboard' if target=='dashboard' else 'runtime'},'original_dashboard':old,'containers':{name:{'image':old,'state':'running' if name!='aiql-live' else 'exited','healthy':True,'id':name+'-original'} for name in ('aiql-operational','aiql-live','aiql-development','aiql-dashboard-paper')}}
            state['dashboard_enabled']=not cold
            state['fail_restore']=restore_failure
            state['fail_stop']=stop_failure
            if cold:state['containers'].pop('aiql-dashboard-paper')
            if first_install:
                state['dashboard_enabled']=False
                state['containers'].pop('aiql-dashboard-paper',None)
                for relative in ('srv/aiql/deployments/dashboard.current','usr/local/bin/aiql-dashboard-paper-run','etc/systemd/system/aiql-dashboard.service'):(root/relative).unlink()
            state_path=root/'state.json';state_path.write_text(json.dumps(state))
            for prefix in ('/srv/aiql','/var/lib/aiql-host','/run/aiql-secrets','/usr/local/bin','/etc/systemd/system','/etc/aiql'):
                script=script.replace(prefix,(root/prefix.lstrip('/')).as_posix())
            script=script.replace('${AWS::Region}','ap-east-2').replace('${ProjectName}','ai-quant-lab').replace('${ArtifactBucket}','test-bucket').replace('${AlertTopic}','test-topic').replace('${!secret_mounts[@]}','${secret_mounts[@]}').replace('${!host_mounts[@]}','${host_mounts[@]}')
            binary_path=(root/'bin').as_posix()
            if os.name=='nt':binary_path='/'+binary_path[0].lower()+binary_path[2:]
            script=script.replace('set -euo pipefail','set -euo pipefail\nexport PATH="'+binary_path+':$PATH"',1)
            script_path=root/'host.sh';script_path.write_text(script,encoding='utf-8',newline='\n')
            for name in ('docker','systemctl','curl','install','aws','chown','flock','sleep'):
                wrapper=root/'bin'/name
                wrapper.write_text('#!/bin/sh\nexec python "'+(ROOT/'tests/cloud/component_host_fake.py').as_posix()+'" '+name+' "$@"\n',encoding='utf-8',newline='\n')
                wrapper.chmod(0o755)
            env={**os.environ,'PATH':str(root/'bin')+os.pathsep+os.environ['PATH'],'MSYS2_ARG_CONV_EXCL':'*','AIQL_COMPONENT_FAKE_STATE':str(state_path),'AIQL_COMPONENT_FAKE_ROOT':str(root),'AIQL_COMPONENT_FAKE_REPOSITORY':str(ROOT)}
            result=subprocess.run([bash,str(script_path),'release-'+target,new],env=env,cwd=root,text=True,capture_output=True,timeout=60)
            observed=json.loads(state_path.read_text());self.assertEqual(observed['containers']['aiql-operational'],state['containers']['aiql-operational'])
            self.assertEqual(observed['containers']['aiql-live'],state['containers']['aiql-live'])
            self.assertEqual((root/'srv/aiql/deployments/paper.current').read_text(),old+'\n')
            self.assertEqual((root/'srv/aiql/paper/runtime/agent-paper-runtime-context.json').read_text(),'{"task_id":"original"}')
            lock='development-control.lock' if target=='development' else 'dashboard-control.lock'
            self.assertTrue((root/'var/lib/aiql-host'/lock).exists())
            self.assertFalse((root/'var/lib/aiql-host/control.lock').exists())
            self.assertEqual(result.returncode==0,not failed,result.stdout+result.stderr)
            if first_install and failed:self.assertFalse((root/'srv/aiql/deployments/dashboard.current').exists())
            else:self.assertEqual((root/'srv/aiql/deployments'/f'{target}.current').read_text().strip(),old if failed else new)
            if not failed:self.assertIn('"protected_paper_state_unchanged":true',result.stdout)
            else:self.assertIn('rollback='+('false' if restore_failure or stop_failure else 'true'),result.stderr)
            if failed and target=='dashboard' and not first_install:
                self.assertEqual(observed['dashboard_enabled'],not cold)
                self.assertEqual('aiql-dashboard-paper' in observed['containers'],not cold and not restore_failure)
                self.assertEqual((root/'usr/local/bin/aiql-dashboard-paper-run').read_text(),'old-runner')
            if first_install and failed:
                self.assertFalse((root/'usr/local/bin/aiql-dashboard-paper-run').exists())
                self.assertFalse((root/'etc/systemd/system/aiql-dashboard.service').exists())
            forbidden=[call for call in observed['calls'] if call[0]=='aws' and any('SHIOAJI' in arg for arg in call)]
            self.assertEqual(forbidden,[])
    def test_development_success_and_failure_leave_paper_unchanged(self):
        for failed in (False,True):
            with self.subTest(failed=failed):self.run_release('development',failed)
    def test_dashboard_success_and_failure_leave_paper_unchanged(self):
        for failed in (False,True):
            with self.subTest(failed=failed):self.run_release('dashboard',failed)
    def test_dashboard_failure_restores_originally_stopped_service(self):
        self.run_release('dashboard',failed=True,cold=True)
    def test_dashboard_restore_error_is_not_reported_as_success(self):
        self.run_release('dashboard',failed=True,restore_failure=True)
    def test_initial_dashboard_stop_failure_is_not_a_successful_rollback(self):
        self.run_release('dashboard',failed=True,first_install=True,stop_failure=True)

    def test_host_installer_failure_preserves_the_existing_controller(self):
        source=(ROOT/'deploy/host/install-control').read_text(encoding='utf-8')
        bash=str(Path(r'C:\Program Files\Git\bin\bash.exe')) if os.name=='nt' else shutil.which('bash')
        for failure in ('write','syntax','second_controller','reload'):
            with self.subTest(failure=failure),tempfile.TemporaryDirectory() as temporary:
                root=Path(temporary);binary=root/'bin';binary.mkdir();target=root/'usr/local/bin';target.mkdir(parents=True)
                units=root/'etc/systemd/system';units.mkdir(parents=True)
                config_dir=root/'etc/aiql';config_dir.mkdir(parents=True)
                state_dir=root/'var/lib/aiql-host';state_dir.mkdir(parents=True)
                bundle=root/'bundle';bundle.mkdir()
                originals={}
                for name in ('aiql-host','aiql-agent-paper','market_input_diagnostics.py','portfolio_recovery.py','paper_configuration.py','paper_switch.py','daily_release.py','historical_market.py','aiql-watchdog','aiql-watchdog.service','aiql-watchdog.timer','aiql-daily-review.service','aiql-daily-review.timer'):
                    shutil.copyfile(ROOT / ('tools/ops/lib/paper_configuration.py' if name == 'paper_configuration.py' else 'deploy/host/' + name), bundle/name)
                    if name in {'market_input_diagnostics.py','portfolio_recovery.py'}: continue  # First Host installation of these helpers.
                    installed=(units if name.endswith(('.service','.timer')) else target)/name
                    installed.write_text('original-'+name);originals[installed]='original-'+name
                old_config=config_dir/'host-control.conf';old_config.write_text('REGION=original\n');originals[old_config]='REGION=original\n'
                new_config=bundle/'host-control.conf';new_config.write_text('REGION=new\n')
                modified=source
                for original,replaced in (('/usr/local/bin',target),('/etc/systemd/system',units),('/etc/aiql',config_dir),('/var/lib/aiql-host',state_dir)):
                    modified=modified.replace(original,replaced.as_posix())
                path=binary.as_posix();path=('/'+path[0].lower()+path[2:]) if os.name=='nt' else path
                modified=modified.replace('set -euo pipefail','set -euo pipefail\nexport PATH="'+path+':$PATH"',1)
                counter=(root/'counter').as_posix()
                (binary/'python3').write_text('#!/bin/sh\nexec python "$@"\n', encoding='utf-8', newline='\n');(binary/'python3').chmod(0o755)
                (binary/'flock').write_text('#!/bin/sh\nexit 0\n',encoding='utf-8',newline='\n');(binary/'flock').chmod(0o755)
                systemctl='#!/bin/sh\nif [ "$1" = show ]; then printf "UnitFileState=enabled\\nActiveState=active\\n"; fi\n'
                if failure=='reload':
                    systemctl+='if [ "$1" = daemon-reload ] && [ ! -e "'+counter+'" ]; then touch "'+counter+'"; exit 19; fi\n'
                systemctl+='exit 0\n'
                (binary/'systemctl').write_text(systemctl,encoding='utf-8',newline='\n');(binary/'systemctl').chmod(0o755)
                if failure=='syntax':(bundle/'aiql-host').write_text('if broken syntax\n')
                elif failure=='write':
                    adapter=binary/'install';adapter.write_text('#!/bin/sh\nif [ "$1" != -d ]; then echo injected_write_failure >&2; exit 19; fi\nexec /usr/bin/install "$@"\n',encoding='utf-8',newline='\n');adapter.chmod(0o755)
                elif failure=='second_controller':
                    adapter=binary/'mv'
                    adapter.write_text('#!/bin/sh\ncount=$(cat "'+counter+'" 2>/dev/null || echo 0)\ncount=$((count+1))\nprintf "%s" "$count" > "'+counter+'"\nif [ "$count" -eq 3 ]; then exit 19; fi\nexec /usr/bin/mv "$@"\n',encoding='utf-8',newline='\n');adapter.chmod(0o755)
                installer=bundle/'install-control';installer.write_text(modified,encoding='utf-8',newline='\n')
                result=subprocess.run([bash,str(installer),str(new_config)],text=True,capture_output=True,cwd=root,timeout=20)
                self.assertNotEqual(result.returncode,0)
                for path,original in originals.items():self.assertEqual(path.read_text(),original,result.stdout+result.stderr)
                self.assertFalse((target/'market_input_diagnostics.py').exists())
                self.assertFalse((target/'portfolio_recovery.py').exists())
                if failure in ('second_controller','reload'):self.assertIn('rollback=true',result.stderr)
                if failure=='write':self.assertIn('injected_write_failure',result.stderr)
                if failure=='syntax':self.assertIn('syntax',result.stderr)
                self.assertEqual(list(state_dir.glob('control-install.*')),[])
                self.assertEqual(list(root.rglob('.aiql-install.*')),[])

if __name__=='__main__':unittest.main()
