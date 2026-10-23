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
        self.assertIn('build-host-control.py',str(jobs['source']['steps']))
        go_setup = [step for step in jobs['source']['steps'] if str(step.get('uses','')).startswith('actions/setup-go@')]
        self.assertEqual(len(go_setup),1)
        self.assertEqual(go_setup[0]['with']['go-version'],'1.26.5')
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
                   'image_digest': 'sha256:' + 'a' * 64, 'timers_enabled_active': True,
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


if __name__=='__main__':unittest.main()
