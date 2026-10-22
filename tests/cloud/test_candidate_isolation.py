"""Exercise the installed candidate controller through process adapters."""
import json
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class CandidateHostIsolationTests(unittest.TestCase):
    def run_candidate(self, failed=False, malicious_finalize=False):
        script = (ROOT / "deploy/host/aiql-host").read_text(encoding="utf-8")
        bash = r"C:\Program Files\Git\bin\bash.exe" if os.name == "nt" else shutil.which("bash")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prefix = "sha256:"
            old, new = prefix + "a" * 64, prefix + "b" * 64
            for path in ("srv/aiql/deployments", "srv/aiql/paper/runtime", "var/lib/aiql-host", "usr/local/bin", "etc/aiql", "bin"):
                (root / path).mkdir(parents=True)
            # The Trial request still arrives through the bash S3 transfer until the
            # local verification replaces it; REGION and ARTIFACT_BUCKET feed only that.
            (root / "etc/aiql/host-control.conf").write_text("PROJECT_NAME=ai-quant-lab\nCONTROL_BUNDLE_SHA256=fixture\nSECRETS_DIR=/etc/aiql/secrets\nREGION=ap-east-2\nARTIFACT_BUCKET=test-bucket\n")
            controller=root / "usr/local/bin/aiql-host"
            controller.write_text("protected-controller")
            (root / "srv/aiql/deployments/paper.current").write_text(old + "\n")
            (root / "srv/aiql/paper/runtime/agent-paper-runtime-context.json").write_text('{"task_id":"running-paper"}')
            uuid_path = root / "uuid"
            uuid_path.write_text("12345678-1234-1234-1234-123456789abc\n")
            memory_path = root / "meminfo"
            memory_path.write_text("MemAvailable: 1572864 kB\n")
            request = {"release_id": "candidate-test", "runtime_context": {"exact_image_digest": new}}
            protected = {name: {"id": name, "image": old, "state": "running" if name != "aiql-live" else "created", "healthy": True} for name in ("aiql-operational", "aiql-live")}
            state = {"calls": [], "bad_images": [], "image_kinds": {old: "runtime", new: "runtime"}, "candidate_failed": failed, "candidate_request": request, "containers": protected}
            state_path = root / "state.json"
            state_path.write_text(json.dumps(state))
            for path in ("/srv/aiql", "/var/lib/aiql-host", "/run/aiql-secrets", "/usr/local/bin", "/etc/systemd/system", "/etc/aiql"):
                script = script.replace(path, (root / path.lstrip("/")).as_posix())
            script = script.replace("/proc/sys/kernel/random/uuid", uuid_path.as_posix())
            script = script.replace("/proc/meminfo", memory_path.as_posix())
            replacements = {"AWS::Region": "ap-east-2", "ProjectName": "ai-quant-lab", "ArtifactBucket": "test-bucket", "AlertTopic": "test-topic"}
            for key, value in replacements.items():
                script = script.replace("$" + "{" + key + "}", value)
            for name in ("secret_mounts", "host_mounts", "asset_mounts"):
                script = script.replace("$" + "{!" + name + "[@]}", "$" + "{" + name + "[@]}")
            binary = (root / "bin").as_posix()
            if os.name == "nt":
                binary = "/" + binary[0].lower() + binary[2:]
            script = script.replace("set -euo pipefail", 'set -euo pipefail\nexport PATH="' + binary + ':$PATH"', 1)
            script_path = root / "host.sh"
            script_path.write_text(script, encoding="utf-8", newline="\n")
            for name in ("docker", "systemctl", "curl", "install", "aws", "chown", "flock", "sleep", "python3"):
                wrapper = root / "bin" / name
                wrapper.write_text('#!/bin/sh\nexec python "' + (ROOT / "tests/cloud/component_host_fake.py").as_posix() + '" ' + name + ' "$@"\n', encoding="utf-8", newline="\n")
                wrapper.chmod(0o755)
            env = {**os.environ, "MSYS2_ARG_CONV_EXCL": "*", "AIQL_COMPONENT_FAKE_STATE": str(state_path), "AIQL_COMPONENT_FAKE_ROOT": str(root), "AIQL_COMPONENT_FAKE_REPOSITORY": str(ROOT)}
            result = subprocess.run([bash, str(script_path), "verify-trial-candidate", "paper-controls/candidate.json"], env=env, cwd=root, capture_output=True, text=True, timeout=60)
            observed = json.loads(state_path.read_text())
            self.assertEqual(result.returncode == 0, not failed, result.stdout + result.stderr)
            self.assertEqual(observed["containers"], protected)
            self.assertEqual((root / "srv/aiql/deployments/paper.current").read_text(), old + "\n")
            self.assertEqual((root / "srv/aiql/paper/runtime/agent-paper-runtime-context.json").read_text(), '{"task_id":"running-paper"}')
            self.assertTrue((root / "var/lib/aiql-host/candidate-control.lock").exists())
            self.assertFalse((root / "var/lib/aiql-host/control.lock").exists())
            self.assertEqual(list((root / "var/lib/aiql-host").glob("candidate-request.*")), [])
            if failed:
                self.assertNotIn('"status":"candidate_verified"', result.stdout)
            else:
                self.assertIn('"protected_paper_state_unchanged":true', result.stdout)
                self.assertTrue(list((root / "srv/aiql/candidates").rglob("observation.json")))
            if malicious_finalize:
                observation=next((root / "srv/aiql/candidates").rglob("observation.json"))
                checksum=hashlib.sha256(observation.read_bytes()).hexdigest()
                lineage=json.loads(observation.read_bytes())["ssm_lineage"]
                provider=json.dumps({"CommandId":lineage["command_id"],"InstanceId":lineage["instance_id"],"Status":"Success","ResponseCode":0,"StandardOutputContent":checksum})
                observed["provider_raw"]=provider
                observed["malicious_finalize"]=True
                observed["finalize_request"]={"candidate":"candidate-test/12345678123412341234123456789abc","observation_sha256":checksum,"ssm_terminal_object_key":"paper-controls/terminal.json","ssm_terminal_sha256":hashlib.sha256(provider.encode()).hexdigest(),"qa_owner":"independent-qa"}
                state_path.write_text(json.dumps(observed))
                finalized=subprocess.run([bash,str(script_path),"finalize-trial-candidate","paper-controls/finalize.json"],env=env,cwd=root,capture_output=True,text=True,timeout=60)
                self.assertTrue(json.loads(state_path.read_text()).get("symlink_attack_created"),finalized.stdout+finalized.stderr)
                self.assertNotEqual(finalized.returncode,0,finalized.stdout+finalized.stderr)
                self.assertEqual(controller.read_text(),"protected-controller")
                self.assertEqual(hashlib.sha256(observation.read_bytes()).hexdigest(),checksum)
                self.assertFalse(list((root / "srv/aiql/candidates").rglob("attestation/finalized.json")))
                self.assertIn('aiql-trial-finalize-', finalized.stderr+json.dumps(json.loads(state_path.read_text())["calls"]))

    def test_complete_and_failed_candidates_preserve_running_paper(self):
        for failed in (False, True):
            with self.subTest(failed=failed):
                self.run_candidate(failed)

    @unittest.skipIf(os.name == "nt", "Linux symlink attack is exercised on the GitHub runner")
    def test_finalize_cannot_write_host_files_through_candidate_symlinks(self):
        self.run_candidate(malicious_finalize=True)


if __name__ == "__main__":
    unittest.main()
