"""Runs deploy/host/aiql-agent-deploy and the SSM document's command script
against stubs.

The deploy script's host paths are rewritten into a temporary directory and
its PATH gets a stub directory first (flock, tar, sha256sum stay real). Each
case checks that bad arguments and requests, downgrades, wrong digests or image
IDs, a busy lock and a changed bundle are refused, that a research-host build
is imported at any time of day, that a verified bundle reaches install-control
and a verified Dashboard image reaches release-dashboard, both with fd 9 closed.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import resource
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "deploy/host/aiql-agent-deploy"
TEMPLATE = ROOT / "deploy/aws-host/template.yaml"
COMMIT = "a" * 40
OLDER = "b" * 40
HOST = "ai-quant-lab-artifactbucket-rmywyeyqr838.s3.ap-east-2.amazonaws.com"
LAYERS = ["sha256:" + "1" * 64, "sha256:" + "2" * 64]
CONFIG = json.dumps({"os": "linux", "architecture": "arm64", "rootfs": {"type": "layers", "diff_ids": LAYERS}}).encode()
# Docker on the research host names an image by its config digest; this host's
# containerd store names it by the manifest its OCI index points to.
CONFIG_ID = "sha256:" + hashlib.sha256(CONFIG).hexdigest()
MANIFEST = json.dumps({"schemaVersion": 2, "config": {"digest": CONFIG_ID},
                       "layers": [{"digest": "sha256:" + "3" * 64}] * len(LAYERS)}).encode()
LOCAL_ID = "sha256:" + hashlib.sha256(MANIFEST).hexdigest()

# git: records calls; merge-base answers from AIQL_FAKE_ANCESTORS ("x..y" pairs);
# worktree add creates the directory.
GIT = r'''#!/bin/bash
echo "git $*" >> "$AIQL_CALLS"
args=("$@"); test "${args[0]}" = -C && args=("${args[@]:2}")
case "${args[0]}" in
  fetch|cat-file) exit 0 ;;
  merge-base) case " $AIQL_FAKE_ANCESTORS " in *" ${args[2]}..${args[3]} "*) exit 0 ;; *) exit 1 ;; esac ;;
  worktree) test "${args[1]}" = add && mkdir -p "${args[4]}"; exit 0 ;;
esac
exit 0
'''
# curl: -o copies the fixture named by the URL's file name from AIQL_FIXTURES.
CURL = r'''#!/bin/bash
echo "curl $*" >> "$AIQL_CALLS"
while test $# -gt 0; do case "$1" in -o) out=$2; shift 2 ;; https://*) url=${1%%\?*}; shift ;; *) shift ;; esac; done
cp "$AIQL_FIXTURES/${url##*/}" "$out"
'''
# docker: load reports AIQL_FAKE_TAG; inspect answers the ID, the layers and the platform.
DOCKER = r'''#!/bin/bash
echo "docker $*" >> "$AIQL_CALLS"
case "$1" in
  load) echo "Loaded image: $AIQL_FAKE_TAG" ;;
  image) case "$2" in inspect) echo "$AIQL_FAKE_ID $AIQL_FAKE_LAYERS $AIQL_FAKE_PLATFORM" ;; ls) echo "$AIQL_FAKE_TAG"; echo aiql-dashboard:older ;; esac ;;
esac
'''
PASS = '#!/bin/bash\nwhile test "${1#-}" != "$1"; do shift 2; done\nexec "$@"\n'
# aiql-agent-paper: records its arguments and whether fd 9 (the lock) leaked; AIQL_FAKE_RELEASE sets the exit code.
PAPER = r'''#!/bin/bash
echo "aiql-agent-paper $*" >> "$AIQL_CALLS"
if test -e /proc/self/fd/9; then echo "aiql-agent-paper leaked" >> "$AIQL_CALLS"; fi
test "${AIQL_FAKE_RELEASE:-0}" = 0 && echo '{"status":"deployed","target":"dashboard"}'
exit "${AIQL_FAKE_RELEASE:-0}"
'''


class AgentDeployTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="aiql-agent-deploy-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", str(self.tmp)])
        self.stubs = self.tmp / "stubs"
        self.stubs.mkdir()
        for name, body in (("git", GIT), ("curl", CURL), ("docker", DOCKER), ("nice", PASS), ("ionice", PASS), ("aiql-agent-paper", PAPER)):
            (self.stubs / name).write_text(body)
            (self.stubs / name).chmod(0o755)
        for name in ("opt", "state", "lock", "etc", "fixtures"):
            (self.tmp / name).mkdir()
        (self.tmp / "etc" / "host-control.conf").write_text(
            "PROJECT_NAME='ai-quant-lab'\nCONTROL_BUNDLE_SHA256='" + "0" * 64 + "'\n")
        text = SCRIPT.read_text(encoding="utf-8")
        for old, new in (("export PATH=", f"export PATH={self.stubs}:"),
                         ("/opt/", f"{self.tmp}/opt/"),
                         ("/var/lib/aiql-host/", f"{self.tmp}/state/"),
                         ("/run/lock", f"{self.tmp}/lock"),
                         ("/etc/aiql/", f"{self.tmp}/etc/")):
            self.assertIn(old, text)
            text = text.replace(old, new)
        self.script = self.tmp / "aiql-agent-deploy"
        self.script.write_text(text)
        self.calls = self.tmp / "calls"
        self.calls.touch()

    def run_deploy(self, action: str, argument: str, *, ancestors: str = "", extra: list[str] | None = None,
                   tag: str = "aiql-paper-runtime:" + COMMIT[:12], layers: list[str] = LAYERS, local_id: str = LOCAL_ID,
                   platform: str = "linux/arm64", memory_limit: int | None = None,
                   release_exit: int = 0) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ, AIQL_FAKE_ANCESTORS=ancestors, AIQL_CALLS=str(self.calls), AIQL_FAKE_RELEASE=str(release_exit),
                   AIQL_FIXTURES=str(self.tmp / "fixtures"), AIQL_FAKE_TAG=tag, AIQL_FAKE_ID=local_id,
                   AIQL_FAKE_LAYERS=json.dumps(layers, separators=(",", ":")),
                   AIQL_FAKE_PLATFORM=platform)
        limit = (lambda: resource.setrlimit(resource.RLIMIT_AS, (memory_limit, memory_limit))) if memory_limit else None
        return subprocess.run(["bash", str(self.script), action, argument, *(extra or [])],
                              capture_output=True, text=True, env=env, timeout=30, preexec_fn=limit)

    def error(self, result: subprocess.CompletedProcess[str]) -> str:
        self.assertEqual(result.returncode, 2, result.stderr)
        return json.loads(result.stderr.strip().splitlines()[-1])["error_code"]

    def make_bundle(self, content: bytes = b"bundle") -> str:
        sha = hashlib.sha256(content).hexdigest()
        bundle = self.tmp / "opt" / f"aiql-host-control-{sha[:8]}"
        bundle.mkdir()
        (bundle / "host-control.tar.gz").write_bytes(content)
        (bundle / "host-control.conf").write_text(f"PROJECT_NAME='ai-quant-lab'\nCONTROL_BUNDLE_SHA256='{sha}'\n")
        # The stub installer records its arguments and whether fd 9 (the lock) leaked into it.
        (bundle / "install-control").write_text(
            f'#!/bin/bash\necho "$*" > {self.tmp}/installed\nif test -e /proc/self/fd/9; then echo leaked >> {self.tmp}/installed; fi\n')
        return sha

    @staticmethod
    def archive(files: dict[str, bytes]) -> bytes:
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            for name, content in files.items():
                info = tarfile.TarInfo(name)
                info.size = len(content)
                archive.addfile(info, io.BytesIO(content))
        return buffer.getvalue()

    def fixtures(self, target: str = "linux/arm64", image_platform: str = "linux/arm64",
                 repo_tag: str = "aiql-paper-runtime:" + COMMIT[:12], index_tag: str | None = None,
                 extra_manifest: bool = False, image_name: str = "runtime-image.tar.gz") -> tuple[str, str]:
        """Writes the research host's two archives (laid out as docker save does) and returns their digests."""
        system, architecture = image_platform.split("/")
        config = CONFIG.replace(b'"linux", "architecture": "arm64"', f'"{system}", "architecture": "{architecture}"'.encode())
        config_id = "sha256:" + hashlib.sha256(config).hexdigest()
        manifest = MANIFEST.replace(CONFIG_ID.encode(), config_id.encode())
        descriptor = {"mediaType": "application/vnd.oci.image.manifest.v1+json", "digest": "sha256:" + hashlib.sha256(manifest).hexdigest(),
                      "annotations": {"io.containerd.image.name": "docker.io/library/" + (index_tag or repo_tag)}}
        image = self.archive({"blobs/sha256/" + config_id[7:]: config, "blobs/sha256/" + descriptor["digest"][7:]: manifest,
                              "blobs/sha256/" + "3" * 64: b"layer" * 1000, "oci-layout": b'{"imageLayoutVersion":"1.0.0"}',
                              "index.json": json.dumps({"schemaVersion": 2, "manifests": [descriptor] * (2 if extra_manifest else 1)}).encode(),
                              "manifest.json": json.dumps([{"Config": "blobs/sha256/" + config_id[7:], "RepoTags": [repo_tag], "Layers": []}]).encode()})
        bundle = self.archive({"host-control-build.json": json.dumps({"target": target}).encode(), "install-control": b"#!/bin/bash\n"})
        (self.tmp / "fixtures" / image_name).write_bytes(image)
        (self.tmp / "fixtures" / "host-control.tar.gz").write_bytes(bundle)
        return hashlib.sha256(image).hexdigest(), hashlib.sha256(bundle).hexdigest()

    def request(self, image_sha: str = "d" * 64, bundle_sha: str = "e" * 64, commit: str = COMMIT, **change: object) -> str:
        prefix = f"https://{HOST}/transfers/paper/builds/{commit[:12]}/"
        value = {"schema_version": 1, "image_url": prefix + "runtime-image.tar.gz?X-Amz-Signature=s",
                 "bundle_url": prefix + "host-control.tar.gz?X-Amz-Signature=s", "image_id": CONFIG_ID,
                 "image_sha256": image_sha, "bundle_sha256": bundle_sha, **change}
        encoded = base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")
        return f"{commit}:{encoded}"

    def dashboard_request(self, image_sha: str = "d" * 64, commit: str = COMMIT, **change: object) -> str:
        value = {"schema_version": 1, "image_url": f"https://{HOST}/transfers/paper/builds/{commit[:12]}/dashboard-image.tar.gz?X-Amz-Signature=s",
                 "image_id": CONFIG_ID, "image_sha256": image_sha, **change}
        encoded = base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")
        return f"{commit}:{encoded}"

    def dashboard_fixture(self, **change: object) -> str:
        image_sha, _ = self.fixtures(repo_tag="aiql-dashboard:" + COMMIT[:12], image_name="dashboard-image.tar.gz", **change)
        return image_sha

    def test_arguments_are_checked_before_anything_runs(self) -> None:
        other = f"https://{HOST}/transfers/paper/builds/{OLDER[:12]}/runtime-image.tar.gz?X-Amz-Signature=s"
        cases = [
            ("status", "", "argument_invalid"),
            ("status", "x", "action_not_allowed"),
            ("build-release", COMMIT, "action_not_allowed"),
            ("import-release", COMMIT[:39] + ":e30", "commit_invalid"),
            ("import-release", COMMIT.upper() + ":e30", "commit_invalid"),
            ("import-release", COMMIT, "argument_invalid"),
            ("import-release", COMMIT + ";id", "argument_invalid"),
            ("import-release", COMMIT + ":" + "e" * 16385, "argument_invalid"),
            ("import-release", COMMIT + ":e30", "request_invalid"),
            ("import-release", self.request(image_url=other), "request_invalid"),
            ("import-release", self.request(bundle_url="https://example.com/transfers/paper/builds/aaaaaaaaaaaa/host-control.tar.gz?X-Amz-Signature=s"), "request_invalid"),
            ("import-release", self.request(image_id="sha256:x"), "request_invalid"),
            ("import-release", self.request(image_sha="D" * 64), "request_invalid"),
            ("import-release", self.request(extra=1), "request_invalid"),
            ("import-dashboard", COMMIT, "argument_invalid"),
            ("import-dashboard", COMMIT[:39] + ":e30", "commit_invalid"),
            ("import-dashboard", COMMIT + ":e30", "request_invalid"),
            ("import-dashboard", self.request(), "request_invalid"),
            ("import-dashboard", self.dashboard_request(image_url=other), "request_invalid"),
            ("import-dashboard", self.dashboard_request(image_url=f"https://{HOST}/transfers/paper/builds/{COMMIT[:12]}/runtime-image.tar.gz?X-Amz-Signature=s"), "request_invalid"),
            ("import-dashboard", self.dashboard_request(image_url=f"https://{HOST}/transfers/paper/builds/{COMMIT[:12]}/dashboard-image.tar.gz"), "request_invalid"),
            ("import-dashboard", self.dashboard_request(image_id="sha256:x"), "request_invalid"),
            ("import-dashboard", self.dashboard_request(extra=1), "request_invalid"),
            ("install-control", "c" * 63, "bundle_sha256_invalid"),
            ("upgrade-paired", "/".join(["r", "c", "p", "sha256:i", "t", "sha256:j"]), "argument_invalid"),
            ("upgrade-paired", "/".join(["r", "c", "p", "sha256:i", "t", "sha256:j", "d" * 64, "x"]), "argument_invalid"),
            ("upgrade-paired", "/".join(["-r", "c", "p", "sha256:i", "t", "sha256:j", "d" * 64]), "argument_invalid"),
            ("upgrade-paired", "/".join(["r", "c", "p", "sha256:i", "..", "sha256:j", "d" * 64]), "argument_invalid"),
            ("upgrade-paired-recover", "d" * 64 + "/../x.json", "argument_invalid"),
            ("upgrade-paired-recover", "d" * 64 + "/.x.json", "request_name_invalid"),
        ]
        for action, argument, expected in cases:
            with self.subTest(action=action, argument=argument):
                self.assertEqual(self.error(self.run_deploy(action, argument)), expected)
        self.assertEqual(self.error(self.run_deploy("import-release", self.request(), extra=["more"])), "usage_invalid")
        self.assertEqual(self.calls.read_text(), "")

    def test_imports_only_main_commits_never_downgrade(self) -> None:
        self.assertEqual(self.error(self.run_deploy("import-release", self.request())), "commit_not_on_main")
        # A real request is about 5 KB (presigned URLs carry a session token); checking it
        # must fit in a small fraction of the 2 GB Paper host.
        prefix = f"https://{HOST}/transfers/paper/builds/{COMMIT[:12]}/"
        query = "?X-Amz-Security-Token=" + "t" * 1800 + "&X-Amz-Signature=s"
        real = self.request(image_url=prefix + "runtime-image.tar.gz" + query, bundle_url=prefix + "host-control.tar.gz" + query)
        self.assertGreater(len(real), 4800)
        self.assertEqual(self.error(self.run_deploy("import-release", real, memory_limit=512 << 20)), "commit_not_on_main")
        (self.tmp / "state" / "agent-last-build").write_text(OLDER + "\n")
        on_main = f"{COMMIT}..origin/main"
        self.assertEqual(self.error(self.run_deploy("import-release", self.request(), ancestors=on_main)),
                         "commit_older_than_last_build")
        self.assertNotIn("curl", self.calls.read_text())

    def test_a_research_build_is_imported_only_when_digests_tag_config_and_platform_match(self) -> None:
        on_main = f"{COMMIT}..origin/main"
        for fixture, change, options, expected in (
                ({}, {"image_sha": "f" * 64}, {}, "image_sha256_mismatch"),
                ({}, {"bundle_sha": "f" * 64}, {}, "bundle_sha256_mismatch"),
                ({}, {"image_id": "sha256:" + "9" * 64}, {}, "image_archive_mismatch"),
                ({"repo_tag": "aiql-paper-runtime:other"}, {}, {}, "image_archive_mismatch"),
                ({"image_platform": "linux/amd64"}, {}, {}, "image_archive_mismatch"),
                ({"index_tag": "aiql-paper-runtime:other"}, {}, {}, "image_archive_mismatch"),
                ({"extra_manifest": True}, {}, {}, "image_archive_mismatch"),
                ({}, {}, {"tag": "aiql-paper-runtime:other"}, "image_tag_mismatch"),
                ({}, {}, {"layers": LAYERS[:1]}, "image_layers_mismatch"),
                ({}, {}, {"platform": "linux/amd64"}, "image_platform_mismatch"),
                ({}, {}, {"local_id": "sha256:" + "9" * 64}, "image_id_mismatch")):
            with self.subTest(expected=expected, fixture=fixture, change=change):
                image_sha, bundle_sha = self.fixtures(**fixture)
                request = self.request(change.get("image_sha", image_sha), change.get("bundle_sha", bundle_sha),
                                       **{k: v for k, v in change.items() if k == "image_id"})
                self.calls.write_text("")
                self.assertEqual(self.error(self.run_deploy("import-release", request, ancestors=on_main, **options)), expected)
                self.assertEqual(list((self.tmp / "opt").glob("aiql-import.*")), [])
                self.assertFalse((self.tmp / "state" / "agent-last-build").exists())
                loaded = "docker load" in self.calls.read_text()
                self.assertEqual(loaded, expected in ("image_tag_mismatch", "image_layers_mismatch", "image_platform_mismatch", "image_id_mismatch"))
                self.assertEqual("docker image rm" in self.calls.read_text(), loaded)
        # The archives carry a gzip time stamp, so each fixtures() call has its own digests.
        image_sha, amd64_bundle = self.fixtures("linux/amd64")
        self.assertEqual(self.error(self.run_deploy("import-release", self.request(image_sha, amd64_bundle), ancestors=on_main)),
                         "bundle_platform_mismatch")
        self.assertEqual(list((self.tmp / "opt").glob("aiql-host-control-*")), [])
        image_sha, bundle_sha = self.fixtures()
        # A download left by an import the kernel killed is removed by the next one.
        (self.tmp / "opt" / "aiql-import.killed").mkdir(parents=True)
        result = self.run_deploy("import-release", self.request(image_sha, bundle_sha), ancestors=on_main)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(list((self.tmp / "opt").glob("aiql-import.*")), [])
        body = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual((body["status"], body["source_sha"], body["image_id"], body["config_digest"], body["bundle_sha256"], body["paper_changed"]),
                         ("imported", COMMIT, LOCAL_ID, CONFIG_ID, bundle_sha, False))
        bundle = self.tmp / "opt" / f"aiql-host-control-{bundle_sha[:8]}"
        self.assertIn(f"CONTROL_BUNDLE_SHA256='{bundle_sha}'", (bundle / "host-control.conf").read_text())
        self.assertIn("PROJECT_NAME='ai-quant-lab'", (bundle / "host-control.conf").read_text())
        self.assertEqual((self.tmp / "state" / "agent-last-build").read_text(), COMMIT + "\n")
        self.assertIn("docker load -q -i", self.calls.read_text())
        self.assertNotIn("build", "".join(line for line in self.calls.read_text().splitlines() if line.startswith("docker")))
        # The same commit again returns the recorded result without downloading.
        self.calls.write_text("")
        again = self.run_deploy("import-release", self.request(image_sha, bundle_sha), ancestors=f"{on_main} {COMMIT}..{COMMIT}")
        self.assertEqual(json.loads(again.stdout.strip().splitlines()[-1]), body)
        self.assertNotIn("curl", self.calls.read_text())
        # The imported bundle installs like a built one did.
        self.assertEqual(self.run_deploy("install-control", bundle_sha).returncode, 0)

    def test_a_dashboard_build_is_released_only_from_main_when_digest_tag_config_and_platform_match(self) -> None:
        on_main = f"{COMMIT}..origin/main"
        self.assertEqual(self.error(self.run_deploy("import-dashboard", self.dashboard_request())), "commit_not_on_main")
        (self.tmp / "state" / "agent-last-dashboard").write_text(OLDER + "\n")
        self.assertEqual(self.error(self.run_deploy("import-dashboard", self.dashboard_request(), ancestors=on_main)),
                         "commit_older_than_last_dashboard")
        self.assertNotIn("curl", self.calls.read_text())
        ancestors = f"{on_main} {OLDER}..{COMMIT}"
        tag = "aiql-dashboard:" + COMMIT[:12]
        for fixture, change, options, expected in (
                ({}, {"image_sha": "f" * 64}, {}, "image_sha256_mismatch"),
                ({}, {"image_id": "sha256:" + "9" * 64}, {}, "image_archive_mismatch"),
                # A Paper runtime archive is not a Dashboard image.
                ({"repo_tag": "aiql-paper-runtime:" + COMMIT[:12]}, {}, {}, "image_archive_mismatch"),
                ({"image_platform": "linux/amd64"}, {}, {}, "image_archive_mismatch"),
                ({}, {}, {"tag": "aiql-paper-runtime:" + COMMIT[:12]}, "image_tag_mismatch"),
                ({}, {}, {"tag": tag, "layers": LAYERS[:1]}, "image_layers_mismatch"),
                ({}, {}, {"tag": tag, "local_id": "sha256:" + "9" * 64}, "image_id_mismatch")):
            with self.subTest(expected=expected, fixture=fixture, change=change):
                if "repo_tag" in fixture or "image_platform" in fixture:
                    image_sha, _ = self.fixtures(image_name="dashboard-image.tar.gz", **{"repo_tag": tag, **fixture})
                else:
                    image_sha = self.dashboard_fixture()
                request = self.dashboard_request(change.get("image_sha", image_sha), **{k: v for k, v in change.items() if k == "image_id"})
                self.calls.write_text("")
                self.assertEqual(self.error(self.run_deploy("import-dashboard", request, ancestors=ancestors, **options)), expected)
                self.assertEqual(list((self.tmp / "opt").glob("aiql-import.*")), [])
                self.assertNotIn("aiql-agent-paper", self.calls.read_text())
                self.assertEqual((self.tmp / "state" / "agent-last-dashboard").read_text(), OLDER + "\n")
        image_sha = self.dashboard_fixture()
        # A failed release keeps the previous commit as the floor and passes the failure on.
        self.calls.write_text("")
        failed = self.run_deploy("import-dashboard", self.dashboard_request(image_sha), ancestors=ancestors, tag=tag, release_exit=1)
        self.assertEqual(failed.returncode, 1)
        self.assertEqual((self.tmp / "state" / "agent-last-dashboard").read_text(), OLDER + "\n")
        self.calls.write_text("")
        result = self.run_deploy("import-dashboard", self.dashboard_request(image_sha), ancestors=ancestors, tag=tag)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout.strip().splitlines()[-1])["status"], "deployed")
        calls = self.calls.read_text()
        self.assertIn(f"aiql-agent-paper release-dashboard {LOCAL_ID}\n", calls)
        self.assertNotIn("leaked", calls)
        self.assertEqual([line for line in calls.splitlines() if line.startswith("aiql-agent-paper")], [f"aiql-agent-paper release-dashboard {LOCAL_ID}"])
        self.assertEqual((self.tmp / "state" / "agent-last-dashboard").read_text(), COMMIT + "\n")
        self.assertEqual(list((self.tmp / "opt").glob("aiql-import.*")), [])
        # Only older Dashboard tags are removed, never the one just released.
        self.assertIn("docker image rm aiql-dashboard:older\n", calls)
        self.assertNotIn(f"docker image rm {tag}", calls)
        # A Dashboard import neither changes the Paper build floor nor writes a host control bundle.
        self.assertFalse((self.tmp / "state" / "agent-last-build").exists())
        self.assertEqual(list((self.tmp / "opt").glob("aiql-host-control-*")), [])

    def test_only_a_verified_bundle_is_installed_and_the_lock_does_not_leak(self) -> None:
        self.assertEqual(self.error(self.run_deploy("install-control", "e" * 64)), "bundle_not_built")
        sha = self.make_bundle()
        lock = self.tmp / "lock" / "aiql-agent-deploy.lock"
        # flock hands the lock to sleep, so the whole process group is killed afterwards.
        busy = subprocess.Popen(["flock", str(lock), "sleep", "5"], start_new_session=True)
        self.addCleanup(lambda: busy.poll() is None and os.killpg(busy.pid, 9))
        for _ in range(50):
            if lock.exists() and subprocess.run(["flock", "-n", str(lock), "true"]).returncode != 0:
                break
            subprocess.run(["sleep", "0.1"])
        self.assertEqual(self.error(self.run_deploy("install-control", sha)), "deploy_busy")
        os.killpg(busy.pid, 9)
        busy.wait()
        result = self.run_deploy("install-control", sha)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.tmp / "installed").read_text(), "host-control.conf\n")
        bundle = self.tmp / "opt" / f"aiql-host-control-{sha[:8]}"
        (bundle / "host-control.tar.gz").write_bytes(b"changed")
        self.assertEqual(self.error(self.run_deploy("install-control", sha)), "bundle_sha256_mismatch")
        (bundle / "host-control.tar.gz").write_bytes(b"bundle")
        (bundle / "host-control.conf").write_text("CONTROL_BUNDLE_SHA256='" + "f" * 64 + "'\n")
        self.assertEqual(self.error(self.run_deploy("install-control", sha)), "bundle_configuration_mismatch")
        bundle.rename(self.tmp / "real")
        bundle.symlink_to(self.tmp / "real")
        self.assertEqual(self.error(self.run_deploy("install-control", sha)), "bundle_not_built")


class DocumentCommandTests(unittest.TestCase):
    def run_document(self, action: str, argument: str) -> subprocess.CompletedProcess[str]:
        text = TEMPLATE.read_text(encoding="utf-8")
        block = text[text.index("              runCommand:\n") + len("              runCommand:\n"):text.index("      Tags:", text.index("runCommand:"))]
        lines = yaml.safe_load(block)
        with tempfile.TemporaryDirectory() as directory:
            stub = Path(directory)
            for name in ("aiql-agent-paper", "aiql-agent-deploy"):
                (stub / name).write_text(f'#!/bin/bash\necho "{name} $*"\n')
                (stub / name).chmod(0o755)
            script = "\n".join(lines).replace("{{ action }}", action).replace("{{ argument }}", argument)
            script = script.replace("/usr/local/bin/", f"{stub}/")
            return subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=10)

    def test_deploy_actions_go_to_the_deploy_script_and_others_are_refused(self) -> None:
        self.assertEqual(self.run_document("import-release", COMMIT).stdout, f"aiql-agent-deploy import-release {COMMIT}\n")
        self.assertEqual(self.run_document("import-dashboard", COMMIT).stdout, f"aiql-agent-deploy import-dashboard {COMMIT}\n")
        # release-dashboard itself stays off the list: only an imported, verified image reaches it.
        self.assertEqual(self.run_document("release-dashboard", "sha256:" + "1" * 64).returncode, 2)
        self.assertEqual(self.run_document("build-release", COMMIT).returncode, 2)
        self.assertEqual(self.run_document("migrate-daily", "rel-1").stdout, "aiql-agent-paper migrate-daily rel-1\n")
        # The retired 07:45 review commands are no longer on the allowlist.
        for retired in ("review-enable", "resume-strategy"):
            self.assertEqual(self.run_document(retired, "rel-1").returncode, 2)
        self.assertEqual(self.run_document("install-control", "").returncode, 2)
        self.assertEqual(self.run_document("complete-recovery", "").stdout, "aiql-agent-paper complete-recovery\n")
        self.assertEqual(self.run_document("complete-recovery", "x").returncode, 2)
        refused = self.run_document("portfolio-recover", "x")
        self.assertEqual((refused.returncode, refused.stdout), (2, ""))

    def test_bot_actions_reach_the_paper_control_with_one_bot_or_nothing(self) -> None:
        # workspace/decisions/2026-11-13-bot-host-actions-and-market-service.md
        bot = "d1-opening-weakness"
        self.assertEqual(self.run_document("bot-start", bot).stdout, f"aiql-agent-paper bot-start {bot}\n")
        self.assertEqual(self.run_document("bot-stop", bot).stdout, f"aiql-agent-paper bot-stop {bot}\n")
        self.assertEqual(self.run_document("bot-status", "").stdout, "aiql-agent-paper bot-status\n")
        for action, argument in (("bot-start", ""), ("bot-stop", ""), ("bot-status", bot)):
            refused = self.run_document(action, argument)
            self.assertEqual((refused.returncode, refused.stdout), (2, ""), action)
        # The list has these three and no other bot action.
        for action in ("bot-run", "bot-restart", "bot-logs", "bot-exec", "bot"):
            refused = self.run_document(action, bot)
            self.assertEqual((refused.returncode, refused.stdout), (2, ""), action)


if __name__ == "__main__":
    unittest.main()
