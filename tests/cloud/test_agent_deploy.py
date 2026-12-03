"""Runs deploy/host/aiql-agent-deploy and the SSM document's command script
against stubs.

The deploy script's host paths are rewritten into a temporary directory and
its PATH gets a stub directory first (flock, tar, sha256sum stay real). Each
case checks that bad arguments and requests, downgrades, wrong digests or image
IDs, a busy lock and a changed bundle are refused, that a research-host build
is imported at any time of day, that an import first clears what older releases
left on the volume without touching a release still in use, that a verified
bundle reaches install-control and a verified Dashboard image reaches
release-dashboard, both with fd 9 closed.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import resource
import shutil
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
import unittest.mock

import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "deploy/host/aiql-agent-deploy"
TEMPLATE = ROOT / "deploy/aws-host/template.yaml"
COMMIT = "a" * 40
OLDER = "b" * 40
# The last import before COMMIT in the cleanup cases.
WAITING = "7" * 40
HOST = "ai-quant-lab-artifactbucket-rmywyeyqr838.s3.ap-east-2.amazonaws.com"
LAYERS = ["sha256:" + "1" * 64, "sha256:" + "2" * 64]
CONFIG = json.dumps({"os": "linux", "architecture": "arm64", "rootfs": {"type": "layers", "diff_ids": LAYERS}}).encode()
# Docker on the research host names an image by its config digest; this host's
# containerd store names it by the manifest its OCI index points to.
CONFIG_ID = "sha256:" + hashlib.sha256(CONFIG).hexdigest()
MANIFEST = json.dumps({"schemaVersion": 2, "config": {"digest": CONFIG_ID},
                       "layers": [{"digest": "sha256:" + "3" * 64}] * len(LAYERS)}).encode()
LOCAL_ID = "sha256:" + hashlib.sha256(MANIFEST).hexdigest()

# git: records calls; merge-base answers from AIQL_FAKE_ANCESTORS ("x..y" pairs) and fails
# as git does for a commit it does not have when the second one is in AIQL_FAKE_UNPLACED;
# worktree add creates the directory and, as git does, refuses a path it still has on
# record ("$AIQL_CALLS.worktrees") even when the directory is gone; worktree remove takes a
# checkout on record away and fails for any other path; worktree prune forgets the paths
# whose directory is gone.
GIT = r'''#!/bin/bash
echo "git $*" >> "$AIQL_CALLS"
args=("$@"); test "${args[0]}" = -C && args=("${args[@]:2}")
case "${args[0]}" in
  fetch|cat-file) exit 0 ;;
  merge-base) case " ${AIQL_FAKE_UNPLACED:-} " in *" ${args[3]} "*) exit 128 ;; esac
    case " $AIQL_FAKE_ANCESTORS " in *" ${args[2]}..${args[3]} "*) exit 0 ;; *) exit 1 ;; esac ;;
  worktree) record="$AIQL_CALLS.worktrees"; touch "$record"
    case "${args[1]}" in
      add) grep -qxF -- "${args[4]}" "$record" && exit 128
        mkdir -p "${args[4]}"; echo "${args[4]}" >> "$record"
        if test -n "${AIQL_FAKE_CHECKOUT:-}"; then cp -R "$AIQL_FAKE_CHECKOUT"/. "${args[4]}"; fi ;;
      remove) path="${args[-1]}"; grep -qxF -- "$path" "$record" || exit 128
        rm -rf -- "$path"; kept=$(grep -vxF -- "$path" "$record" || true); printf '%s' "${kept:+$kept$'\n'}" > "$record" ;;
      prune) kept=$(while read -r path; do test -d "$path" && echo "$path"; done < "$record"); printf '%s' "${kept:+$kept$'\n'}" > "$record" ;;
    esac; exit 0 ;;
esac
exit 0
'''
# curl: -o copies the fixture named by the URL's file name from AIQL_FIXTURES.
CURL = r'''#!/bin/bash
echo "curl $*" >> "$AIQL_CALLS"
while test $# -gt 0; do case "$1" in -o) out=$2; shift 2 ;; https://*) url=${1%%\?*}; shift ;; *) shift ;; esac; done
cp "$AIQL_FIXTURES/${url##*/}" "$out"
'''
# docker: load reports AIQL_FAKE_TAG; inspect answers the ID, the layers and the platform;
# image ls of the Runtime repository answers AIQL_FAKE_RUNTIME_IMAGES ("tag id" lines) when set;
# image rm fails when AIQL_FAKE_IMAGE_IN_USE is set, as docker does for an image a container uses,
# and records whether fd 9 (the lock) was still open. Listing the Runtime repository writes
# another image into the pointer file AIQL_FAKE_POINTER_MOVES names, as a finished switch does.
# AIQL_FAKE_SWITCH_BEGINS ("checkout|bundle|sweep|image file") writes that file, as a switch that
# begins while the cleanup runs writes its pending record: when mv sets the first checkout or
# the first bundle directory aside, when ionice removes the first directory set aside, or when
# docker removes the first image.
DOCKER = r'''#!/bin/bash
echo "docker $*" >> "$AIQL_CALLS"
case "$1" in
  load) echo "Loaded image: $AIQL_FAKE_TAG" ;;
  buildx) if test "$2" = inspect; then test -z "${AIQL_FAKE_NO_BUILDER:-}"; exit; fi
    for arg; do case "$arg" in type=local,dest=*) dest=${arg#type=local,dest=} ;; esac; done
    mkdir -p "$dest"; cp "$AIQL_FIXTURES/host-control.tar.gz" "$dest/" ;;
  builder) exit 0 ;;
  image) case "$2" in inspect) echo "$AIQL_FAKE_ID $AIQL_FAKE_LAYERS $AIQL_FAKE_PLATFORM" ;;
    ls) if test -n "${AIQL_FAKE_POINTER_MOVES:-}" && [[ "$*" == *aiql-paper-runtime* ]]; then echo "sha256:$(printf '5%.0s' {1..64})" > "$AIQL_FAKE_POINTER_MOVES"; fi
      if test -n "${AIQL_FAKE_RUNTIME_IMAGES:-}" && [[ "$*" == *aiql-paper-runtime* ]]; then printf '%s\n' "$AIQL_FAKE_RUNTIME_IMAGES"; else echo "$AIQL_FAKE_TAG"; echo aiql-dashboard:older; fi ;;
    rm) if test -e /proc/self/fd/9; then echo "lock open during docker image rm" >> "$AIQL_CALLS"; fi
      if test "${AIQL_FAKE_SWITCH_BEGINS%% *}" = image; then echo "{}" > "${AIQL_FAKE_SWITCH_BEGINS#* }"; fi
      test -z "${AIQL_FAKE_IMAGE_IN_USE:-}" || exit 1 ;; esac ;;
esac
'''
PASS = '#!/bin/bash\nwhile test "${1#-}" != "$1"; do shift 2; done\nexec "$@"\n'
# ionice: as PASS, but a removal of a path that contains AIQL_FAKE_REMOVAL_CUT_SHORT does nothing and fails.
IONICE = r'''#!/bin/bash
while test "${1#-}" != "$1"; do shift 2; done
if test "${AIQL_FAKE_SWITCH_BEGINS%% *}" = sweep && test "$1" = rm && [[ "$*" == *"/.aiql-pruned-"* ]]; then echo "{}" > "${AIQL_FAKE_SWITCH_BEGINS#* }"; fi
if test -n "${AIQL_FAKE_REMOVAL_CUT_SHORT:-}" && test "$1" = rm && [[ "$*" == *"$AIQL_FAKE_REMOVAL_CUT_SHORT"* ]]; then exit 1; fi
exec "$@"
'''
# mv: the real one; after it sets a Host Broker copy aside, the link AIQL_FAKE_BROKER_MOVES names
# ("link target") points at that target, as an install that changes the copy in service does.
MV = r'''#!/bin/bash
REAL_MV "$@" || exit $?
case "${AIQL_FAKE_SWITCH_BEGINS%% *}" in
  checkout) set_aside="/.aiql-pruned-aiql-paper-build-" ;;
  bundle) set_aside="/.aiql-pruned-aiql-host-control-" ;;
  *) set_aside= ;;
esac
if test -n "$set_aside" && [[ "$*" == *"$set_aside"* ]]; then echo "{}" > "${AIQL_FAKE_SWITCH_BEGINS#* }"; fi
if test -n "${AIQL_FAKE_BROKER_MOVES:-}" && [[ "$*" == *"/releases/.pruned-"* ]]; then
  read -r link target <<< "$AIQL_FAKE_BROKER_MOVES"
  ln -sfn "$target" "$link"
fi
exit 0
'''
# df: the root volume has AIQL_FAKE_FREE_KIB free (20 GiB when unset), and 20 GiB once the path
# named by AIQL_FAKE_FULL_WHILE_PRESENT is gone.
DF = r'''#!/bin/bash
free=${AIQL_FAKE_FREE_KIB:-20971520}
if test -n "${AIQL_FAKE_FULL_WHILE_PRESENT:-}" && ! test -e "$AIQL_FAKE_FULL_WHILE_PRESENT"; then free=20971520; fi
echo "Filesystem 1024-blocks Used Available Capacity Mounted on"
echo "/dev/root 41152736 1 $free 1% /"
'''
# basename: the real one, but it fails for a path that contains AIQL_FAKE_BASENAME_FAILS.
BASENAME = r'''#!/bin/bash
if test -n "${AIQL_FAKE_BASENAME_FAILS:-}" && [[ "$*" == *"$AIQL_FAKE_BASENAME_FAILS"* ]]; then exit 1; fi
exec REAL_BASENAME "$@"
'''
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
        for name, body in (("uname", '#!/bin/bash\necho "${AIQL_FAKE_MACHINE:-aarch64}"\n'), ("git", GIT), ("curl", CURL), ("docker", DOCKER), ("nice", PASS), ("ionice", IONICE), ("df", DF), ("aiql-agent-paper", PAPER),
                           ("mv", MV.replace("REAL_MV", shutil.which("mv") or "/bin/mv")),
                           ("basename", BASENAME.replace("REAL_BASENAME", shutil.which("basename") or "/usr/bin/basename"))):
            (self.stubs / name).write_text(body)
            (self.stubs / name).chmod(0o755)
        for name in ("opt", "state", "lock", "etc", "fixtures", "deployments"):
            (self.tmp / name).mkdir()
        (self.tmp / "etc" / "host-control.conf").write_text(
            "PROJECT_NAME='ai-quant-lab'\nCONTROL_BUNDLE_SHA256='" + "0" * 64 + "'\n")
        text = SCRIPT.read_text(encoding="utf-8")
        for old, new in (("export PATH=", f"export PATH={self.stubs}:"),
                         ("/opt/", f"{self.tmp}/opt/"),
                         ("/var/lib/aiql-host/", f"{self.tmp}/state/"),
                         ("/run/lock", f"{self.tmp}/lock"),
                         ("/etc/aiql/", f"{self.tmp}/etc/"),
                         ("/srv/aiql/deployments/", f"{self.tmp}/deployments/")):
            self.assertIn(old, text)
            text = text.replace(old, new)
        self.script = self.tmp / "aiql-agent-deploy"
        self.script.write_text(text)
        self.calls = self.tmp / "calls"
        self.calls.touch()
        self.worktrees = Path(str(self.calls) + ".worktrees")  # the checkouts the git stub has on record

    def run_deploy(self, action: str, argument: str, *, ancestors: str = "", extra: list[str] | None = None,
                   tag: str = "aiql-paper-runtime:" + COMMIT[:12], layers: list[str] = LAYERS, local_id: str = LOCAL_ID,
                   platform: str = "linux/arm64", memory_limit: int | None = None,
                   release_exit: int = 0, machine: str = "aarch64", checkout: str = "",
                   no_builder: str = "") -> subprocess.CompletedProcess[str]:
        env = dict({"AIQL_FAKE_SWITCH_BEGINS": ""}, **os.environ, AIQL_FAKE_MACHINE=machine, AIQL_FAKE_CHECKOUT=checkout,
                   AIQL_FAKE_NO_BUILDER=no_builder, AIQL_FAKE_ANCESTORS=ancestors, AIQL_CALLS=str(self.calls), AIQL_FAKE_RELEASE=str(release_exit),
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
            ("build-release", COMMIT[:39], "commit_invalid"),
            ("build-release", COMMIT + ":e30", "commit_invalid"),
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

    def checkout(self, built: dict[str, object]) -> str:
        """A checkout whose build-runtime-image.sh prints `built` as its last line."""
        root = self.tmp / "checkout"
        (root / "scripts").mkdir(parents=True, exist_ok=True)
        (root / "scripts" / "build-runtime-image.sh").write_text(f"echo building >&2\necho '{json.dumps(built)}'\n")
        return str(root)

    def test_build_release_builds_main_commits_here_for_this_hosts_platform(self) -> None:
        # The home host builds its own release (workspace/plans/2026-12-03-home-host-migration.md).
        on_main = f"{COMMIT}..origin/main"
        self.assertEqual(self.error(self.run_deploy("build-release", COMMIT, machine="riscv64")), "platform_unsupported")
        # Without its memory-capped build container a build never starts.
        self.assertEqual(self.error(self.run_deploy("build-release", COMMIT, no_builder="1")), "builder_missing")
        self.assertNotIn("git", self.calls.read_text())
        self.assertEqual(self.error(self.run_deploy("build-release", COMMIT)), "commit_not_on_main")
        (self.tmp / "state" / "agent-last-build").write_text(OLDER + "\n")
        self.assertEqual(self.error(self.run_deploy("build-release", COMMIT, ancestors=on_main)), "commit_older_than_last_build")
        (self.tmp / "state" / "agent-last-build").unlink()
        good = {"image_id": LOCAL_ID, "source_sha": COMMIT, "source_dirty": False, "platform": "linux/amd64"}
        for built, options, target, expected in (
                ({**good, "source_sha": OLDER}, {}, "linux/amd64", "image_build_failed"),
                ({**good, "source_dirty": True}, {}, "linux/amd64", "image_build_failed"),
                ({**good, "platform": "linux/arm64"}, {}, "linux/amd64", "image_build_failed"),
                (good, {"platform": "linux/arm64"}, "linux/amd64", "image_platform_mismatch"),
                (good, {"local_id": "sha256:" + "9" * 64}, "linux/amd64", "image_platform_mismatch"),
                (good, {"platform": "linux/amd64"}, "linux/arm64", "bundle_platform_mismatch")):
            with self.subTest(expected=expected, built=built, options=options):
                self.fixtures(target)
                self.calls.write_text("")
                result = self.run_deploy("build-release", COMMIT, ancestors=on_main, machine="x86_64",
                                         checkout=self.checkout(built), **options)
                self.assertEqual(self.error(result), expected)
                self.assertFalse((self.tmp / "state" / "agent-last-build").exists())
                self.assertEqual(list((self.tmp / "opt").glob("aiql-import.*")), [])
                self.assertEqual(list((self.tmp / "opt").glob("aiql-host-control-*")), [])
                self.assertIn("docker image rm", self.calls.read_text())
        _, bundle_sha = self.fixtures("linux/amd64")
        self.calls.write_text("")
        result = self.run_deploy("build-release", COMMIT, ancestors=on_main, machine="x86_64",
                                 checkout=self.checkout(good), platform="linux/amd64")
        self.assertEqual(result.returncode, 0, result.stderr)
        body = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual((body["status"], body["source_sha"], body["image_id"], body["platform"], body["bundle_sha256"], body["paper_changed"]),
                         ("built", COMMIT, LOCAL_ID, "linux/amd64", bundle_sha, False))
        calls = self.calls.read_text()
        self.assertIn("docker buildx build --platform linux/amd64 --target host-control", calls)
        # The raw build output stays for root to read.
        log = self.tmp / "state" / "build-logs" / f"{COMMIT[:12]}.log"
        self.assertIn("building", log.read_text())
        self.assertEqual(log.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("curl", calls)
        self.assertNotIn("docker load", calls)
        self.assertNotIn("docker image rm aiql-paper-runtime:" + COMMIT[:12], calls)
        bundle = self.tmp / "opt" / f"aiql-host-control-{bundle_sha[:8]}"
        self.assertIn(f"CONTROL_BUNDLE_SHA256='{bundle_sha}'", (bundle / "host-control.conf").read_text())
        self.assertEqual((self.tmp / "state" / "agent-last-build").read_text(), COMMIT + "\n")
        self.assertEqual(list((self.tmp / "opt").glob("aiql-import.*")), [])
        # The same commit again returns the recorded result without building.
        self.calls.write_text("")
        again = self.run_deploy("build-release", COMMIT, ancestors=f"{on_main} {COMMIT}..{COMMIT}", machine="x86_64")
        self.assertEqual(json.loads(again.stdout.strip().splitlines()[-1]), body)
        self.assertNotIn("buildx build", self.calls.read_text())
        # The built bundle installs like an imported one.
        self.assertEqual(self.run_deploy("install-control", bundle_sha).returncode, 0)

    def old_release(self, letter: str) -> tuple[str, list[Path]]:
        """An earlier import: its image ID, then its build checkout, bundle directory and Host Broker copy."""
        image, bundle = "sha256:" + letter * 64, letter * 64
        build = self.tmp / "opt" / f"aiql-paper-build-{letter * 12}"
        build.mkdir()
        (build / "agent-build.json").write_text(json.dumps({"image_id": image, "bundle_sha256": bundle, "source_sha": letter * 40}))
        (build / "scripts").mkdir()
        directory = self.tmp / "opt" / f"aiql-host-control-{bundle[:8]}"
        directory.mkdir()
        copy = self.tmp / "opt" / "aiql" / "host-broker" / "releases" / (letter * 64)
        copy.mkdir(parents=True)
        (copy / "gateway.py").write_text("")
        return image, [build, directory, copy]

    def host_with_releases(self) -> dict[str, object]:
        """A host that imported five releases: Paper runs 4, 5 came before it, the Live
        skeleton still holds 8, 7 is the last import and waits for its switch, and 6
        was imported before the release Paper runs and belongs to nothing. Beside them
        lie what interrupted work leaves: a checkout without a result, an unpacked
        bundle never renamed, a bundle directory and a Host Broker copy half removed,
        an image loaded by an import that then failed, and things that only look alike."""
        subprocess.run(["rm", "-rf", *(str(self.tmp / name) for name in ("opt", "state", "deployments", "outside"))])
        for name in ("opt", "state", "deployments", "outside"):
            (self.tmp / name).mkdir()
        opt, releases = self.tmp / "opt", self.tmp / "opt" / "aiql" / "host-broker" / "releases"
        host: dict[str, object] = {}
        for name, letter in (("current", "4"), ("previous", "5"), ("unused", "6"), ("waiting", "7"), ("live", "8")):
            host[name], host[name + "_paths"] = self.old_release(letter)
        for pointer, name in (("paper.current", "current"), ("paper.previous", "previous"), ("live.current", "live")):
            (self.tmp / "deployments" / pointer).write_text(f"{host[name]}\n")
        (self.tmp / "deployments" / "paper.host-broker-required").write_text("")
        (self.tmp / "state" / "agent-last-build").write_text(WAITING + "\n")
        (releases.parent / "current").symlink_to(releases / ("4" * 64))
        leftovers = [opt / ("aiql-paper-build-" + "e" * 12), opt / "aiql-host-control-99999999.AbCd12",
                     opt / ".aiql-pruned-aiql-host-control-99999999", releases / (".pruned-" + "9" * 64)]
        installed = opt / "aiql-host-control-00000000"
        lookalikes = [opt / "aiql-paper-build-notacommit", opt / "aiql-host-control-other", opt / ".aiql-pruned-other",
                      releases / ".staging-123", releases / ".pruned-notes", releases / "notes", opt / "ai-quant-lab"]
        for path in (*leftovers, installed, *lookalikes):
            path.mkdir()
        (self.tmp / "outside" / "keep").write_text("kept")
        linked = opt / ("aiql-paper-build-" + "c" * 12)
        linked.symlink_to(self.tmp / "outside")
        host.update(leftovers=leftovers, installed=installed, lookalikes=[*lookalikes, linked], outside=self.tmp / "outside" / "keep")
        # As on a real host, git has every build checkout on record.
        self.worktrees.write_text("".join(f"{path}\n" for path in sorted(opt.glob("aiql-paper-build-*")) if not path.is_symlink()))
        host["images"] = "\n".join(f"aiql-paper-runtime:{str(host[name])[7:19]} {host[name]}" for name in ("current", "previous", "unused", "waiting", "live")) + \
            f"\naiql-paper-runtime:{COMMIT[:12]} sha256:{'f' * 64}\naiql-paper-runtime:hand-tagged sha256:{'6' * 64}"
        return host

    def import_on(self, host: dict[str, object], *, succeeds: bool = True, ancestors: str = "",
                  **environment: str) -> tuple[subprocess.CompletedProcess[str], list[str], list[Path]]:
        """Imports COMMIT on that host; returns the result, the image tags docker was asked
        to remove before the image was loaded, and what the import itself wrote. No import
        there was made after the release Paper runs unless `ancestors` says so."""
        image_sha, bundle_sha = self.fixtures()
        self.calls.write_text("")
        with unittest.mock.patch.dict(os.environ, {"AIQL_FAKE_RUNTIME_IMAGES": str(host["images"]), **environment}):
            result = self.run_deploy("import-release", self.request(image_sha, bundle_sha), ancestors=f"{COMMIT}..origin/main {WAITING}..{COMMIT} {ancestors}")
        if succeeds:
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout.strip().splitlines()[-1])["status"], "imported")
        calls = self.calls.read_text().split("docker load")[0].splitlines()
        removed = [line.split()[-1] for line in calls if line.startswith("docker image rm")]
        written = [self.tmp / "opt" / f"aiql-paper-build-{COMMIT[:12]}", self.tmp / "opt" / f"aiql-host-control-{bundle_sha[:8]}"]
        return result, removed, written

    def assert_untouched(self, host: dict[str, object], written: list[Path], names: tuple[str, ...]) -> None:
        kept = [path for name in names for path in host[name + "_paths"]] + [host["installed"], *host["lookalikes"], *written]  # type: ignore[union-attr,list-item]
        self.assertEqual([path for path in kept if not path.is_dir()], [])
        self.assertEqual(host["outside"].read_text(), "kept")  # type: ignore[union-attr]

    def test_an_import_first_removes_what_older_releases_left_and_keeps_every_release_in_use(self) -> None:
        host = self.host_with_releases()
        result, removed, written = self.import_on(host)
        # Paper's release, the one before it, the Live skeleton's and the one waiting for its switch stay whole.
        self.assert_untouched(host, written, ("current", "previous", "live", "waiting"))
        # The release nothing uses goes, and so does the image a failed import of this commit left.
        self.assertEqual(sorted(removed), ["aiql-paper-runtime:" + "6" * 12, "aiql-paper-runtime:" + COMMIT[:12]])
        self.assertEqual([path for path in (*host["unused_paths"], *host["leftovers"]) if path.exists() or path.is_symlink()], [])  # type: ignore[misc]
        self.assertIn("cleanup=done builds=2 bundles=3 broker_copies=2 images=2", result.stderr.splitlines())
        # Nothing stays set aside, and git has forgotten the checkouts that are gone.
        releases = self.tmp / "opt" / "aiql" / "host-broker" / "releases"
        self.assertEqual(sorted(path.name for path in [*(self.tmp / "opt").glob(".aiql-pruned-*"), *releases.glob(".pruned-*")]),
                         [".aiql-pruned-other", ".pruned-notes"])
        record = self.worktrees.read_text().splitlines()
        self.assertEqual([checkout for checkout in record if not Path(checkout).is_dir()], [])
        self.assertIn(str(written[0]), record)
        # The lock is not handed to anything the cleanup starts, and nothing is forced.
        self.assertNotIn("lock open", self.calls.read_text())
        self.assertFalse(any(" -f" in line or "--force" in line for line in self.calls.read_text().splitlines() if line.startswith("docker")))
        # The import then loads the image it had just cleared away and records it.
        self.assertIn("docker load -q -i", self.calls.read_text())
        self.assertEqual((self.tmp / "state" / "agent-last-build").read_text(), COMMIT + "\n")

    def test_the_cleanup_runs_before_the_free_space_check(self) -> None:
        # The volume is too full until the unused release's checkout is gone: the import goes through.
        host = self.host_with_releases()
        build = host["unused_paths"][0]  # type: ignore[index]
        result, removed, written = self.import_on(host, AIQL_FAKE_FREE_KIB="10485759", AIQL_FAKE_FULL_WHILE_PRESENT=str(build))
        self.assertIn("cleanup=done builds=2 bundles=3 broker_copies=2 images=2", result.stderr.splitlines())
        # Still too full after the cleanup: refused before anything is downloaded, with the cleanup reported.
        host = self.host_with_releases()
        result, removed, written = self.import_on(host, succeeds=False, AIQL_FAKE_FREE_KIB="10485759")
        self.assertEqual(self.error(result), "disk_space_low")
        self.assertIn("cleanup=done builds=2 bundles=3 broker_copies=2 images=2", result.stderr.splitlines())
        self.assertNotIn("curl", self.calls.read_text())
        self.assertFalse((self.tmp / "opt" / f"aiql-paper-build-{COMMIT[:12]}" / "agent-build.json").exists())
        self.assertEqual((self.tmp / "state" / "agent-last-build").read_text(), WAITING + "\n")
        # Exactly the limit is enough.
        host = self.host_with_releases()
        self.import_on(host, AIQL_FAKE_FREE_KIB="10485760")

    def test_the_cleanup_does_nothing_when_an_operation_is_unfinished_or_a_record_cannot_be_trusted(self) -> None:
        def pending(name: str):
            return lambda: (self.tmp / "state" / name).write_text("{}")

        def pointer(name: str, value: str | None):
            path = self.tmp / "deployments" / name
            return lambda: path.unlink() if value is None else path.write_text(value)

        def linked_pointer() -> None:
            (self.tmp / "outside" / "pointer").write_text("sha256:" + "5" * 64 + "\n")
            (self.tmp / "deployments" / "paper.previous").unlink()
            (self.tmp / "deployments" / "paper.previous").symlink_to(self.tmp / "outside" / "pointer")

        def record(letter: str, content: str | None):
            path = self.tmp / "opt" / ("aiql-paper-build-" + letter * 12) / "agent-build.json"
            return lambda: path.unlink() if content is None else path.write_text(content)

        def last_import(content: str | None):
            return record("7", content)

        def facts(letter: str, **change: str) -> str:
            return json.dumps({"image_id": "sha256:" + letter * 64, "bundle_sha256": letter * 64, "source_sha": letter * 40, **change})

        for change, reason in ((pending("paper-switch.pending.json"), "operation_pending"),
                               (pending("host-control-install.pending.json"), "operation_pending"),
                               (pending("portfolio-repair.pending.json"), "operation_pending"),
                               (lambda: (self.tmp / "state" / "paper-switch.pending.json").symlink_to(self.tmp / "state" / "gone"), "operation_pending"),
                               (pointer("paper.current", None), "paper_pointer_missing"),
                               (pointer("paper.current", "aiql-paper-runtime:latest\n"), "pointer_invalid"),
                               (pointer("paper.current", ""), "pointer_invalid"),
                               (pointer("paper.previous", "sha256:" + "5" * 63 + "\n"), "pointer_invalid"),
                               (pointer("live.current", "sha256:" + "8" * 64 + " extra\n"), "pointer_invalid"),
                               (pointer("live.previous", "unknown\n"), "pointer_invalid"),
                               (linked_pointer, "pointer_invalid"),
                               (last_import(None), "last_import_unreadable"),
                               (last_import("{}"), "last_import_unreadable"),
                               (last_import(facts("7", image_id="sha256:7")), "last_import_unreadable"),
                               (last_import(facts("7", bundle_sha256="7" * 63)), "last_import_unreadable"),
                               (last_import(facts("7", source_sha="7" * 12)), "last_import_unreadable"),
                               (last_import(json.dumps({"image_id": "sha256:" + "7" * 64, "bundle_sha256": "7" * 64})), "last_import_unreadable"),
                               # No import on record for the image Paper runs: what came after it cannot be told.
                               (record("4", None), "current_build_unknown"),
                               (record("4", facts("4", image_id="sha256:" + "0" * 64)), "current_build_unknown"),
                               (record("4", json.dumps({"image_id": "sha256:" + "4" * 64, "bundle_sha256": "4" * 64})), "current_build_unknown")):
            with self.subTest(reason=reason):
                host = self.host_with_releases()
                change()
                result, removed, written = self.import_on(host)
                self.assertEqual(removed, [])
                self.assert_untouched(host, written, ("current", "previous", "live", "unused"))
                self.assertEqual([path for path in (*host["leftovers"], *host["waiting_paths"]) if not path.is_dir()], [])  # type: ignore[misc]
                self.assertIn(f"cleanup=skipped reason={reason}", result.stderr.splitlines())

    def test_an_image_goes_only_when_the_listing_can_be_compared_and_docker_allows_it(self) -> None:
        # The listing names images another way than the pointers do: nothing can be compared, every image stays.
        host = self.host_with_releases()
        host["images"] = str(host["images"]).replace("sha256:" + "4" * 64, "sha256:" + "d" * 64)
        result, removed, written = self.import_on(host)
        self.assertEqual(removed, [])
        self.assertIn("cleanup=done builds=2 bundles=3 broker_copies=2 images=unverified", result.stderr.splitlines())
        # A container still uses the old image: docker refuses, the import still succeeds and says so.
        host = self.host_with_releases()
        result, removed, written = self.import_on(host, AIQL_FAKE_IMAGE_IN_USE="1")
        self.assertEqual(sorted(removed), ["aiql-paper-runtime:" + "6" * 12, "aiql-paper-runtime:" + COMMIT[:12]])
        self.assert_untouched(host, written, ("current", "previous", "live", "waiting"))
        self.assertIn("cleanup=done builds=2 bundles=3 broker_copies=2 images=0", result.stderr.splitlines())

    def test_the_first_import_on_a_host_and_the_host_broker_copy_in_service(self) -> None:
        # Nothing was imported here before: no last import to keep, the pointers alone decide.
        host = self.host_with_releases()
        (self.tmp / "state" / "agent-last-build").unlink()
        result, removed, written = self.import_on(host)
        self.assert_untouched(host, written, ("current", "previous", "live"))
        self.assertEqual([path for path in host["waiting_paths"] if path.exists()], [])  # type: ignore[union-attr]
        self.assertIn("cleanup=done builds=3 bundles=4 broker_copies=3 images=3", result.stderr.splitlines())
        # The Host Broker copy in service stays even when no pointer names its image.
        host = self.host_with_releases()
        releases = self.tmp / "opt" / "aiql" / "host-broker" / "releases"
        (releases.parent / "current").unlink()
        (releases.parent / "current").symlink_to(releases / ("6" * 64))
        result, removed, written = self.import_on(host)
        build, bundle, copy = host["unused_paths"]  # type: ignore[misc]
        self.assertTrue(copy.is_dir() and (copy / "gateway.py").is_file())
        self.assertFalse(build.exists() or bundle.exists())
        self.assert_untouched(host, written, ("current", "previous", "live", "waiting"))
        self.assertIn("cleanup=done builds=2 bundles=3 broker_copies=1 images=2", result.stderr.splitlines())
        # The copy in service cannot be read: no copy is moved, only what was already set aside goes.
        for broken in ("missing", "not a release"):
            with self.subTest(current=broken):
                host = self.host_with_releases()
                (releases.parent / "current").unlink()
                if broken == "not a release":
                    (releases.parent / "current").symlink_to(releases / "notes")
                result, removed, written = self.import_on(host)
                self.assertTrue(host["unused_paths"][2].is_dir())  # type: ignore[index]
                self.assertIn("cleanup=done builds=2 bundles=3 broker_copies=1 images=2", result.stderr.splitlines())
        # The copy in service changes while the copies are gone through: it is read again for each one.
        host = self.host_with_releases()
        (self.tmp / "state" / "agent-last-build").unlink()
        result, removed, written = self.import_on(host, AIQL_FAKE_BROKER_MOVES=f"{releases.parent / 'current'} {releases / ('7' * 64)}")
        self.assertFalse(host["unused_paths"][2].exists())  # type: ignore[index]
        self.assertTrue((host["waiting_paths"][2] / "gateway.py").is_file())  # type: ignore[index,operator]
        self.assertIn("cleanup=done builds=3 bundles=4 broker_copies=2 images=3", result.stderr.splitlines())

    def test_every_import_made_after_the_release_paper_runs_is_kept(self) -> None:
        current, unused, tag = "4" * 40, "6" * 40, "aiql-paper-runtime:" + COMMIT[:12]
        everything = ("current", "previous", "live", "waiting", "unused")
        # 6 was imported after the release Paper runs and may still wait for its switch,
        # although 7 and now this import followed it: it stays whole.
        host = self.host_with_releases()
        result, removed, written = self.import_on(host, ancestors=f"{current}..{unused} {current}..{WAITING}")
        self.assert_untouched(host, written, everything)
        self.assertEqual(removed, [tag])
        self.assertIn("cleanup=done builds=1 bundles=2 broker_copies=1 images=1", result.stderr.splitlines())
        # A commit git cannot place is kept as well.
        host = self.host_with_releases()
        result, removed, written = self.import_on(host, AIQL_FAKE_UNPLACED=unused)
        self.assert_untouched(host, written, everything)
        self.assertEqual(removed, [tag])
        self.assertIn("cleanup=done builds=1 bundles=2 broker_copies=1 images=1", result.stderr.splitlines())
        # Two imports recorded the image Paper runs. The older of them is the release
        # Paper runs, so 6, imported between the two, is still after it.
        host = self.host_with_releases()
        twin = self.tmp / "opt" / ("aiql-paper-build-" + "9" * 12)
        twin.mkdir()
        (twin / "agent-build.json").write_text(json.dumps({"image_id": host["current"], "bundle_sha256": "4" * 64, "source_sha": "9" * 40}))
        result, removed, written = self.import_on(host, ancestors=f"{'9' * 40}..{current} {'9' * 40}..{unused}")
        self.assert_untouched(host, written, everything)
        self.assertTrue(twin.is_dir())
        self.assertEqual(removed, [tag])

    def test_the_cleanup_stops_once_something_begins_or_papers_pointer_moves(self) -> None:
        pending = self.tmp / "state" / "paper-switch.pending.json"
        still_there = ("current", "previous", "live", "waiting")
        opt = self.tmp / "opt"
        set_aside = [opt / (".aiql-pruned-aiql-paper-build-" + letter * 12) for letter in "6e"]
        # A switch saves its pending record while the first old checkout is set aside: nothing else is touched.
        host = self.host_with_releases()
        result, removed, written = self.import_on(host, AIQL_FAKE_SWITCH_BEGINS=f"checkout {pending}")
        build, bundle, copy = host["unused_paths"]  # type: ignore[misc]
        self.assertTrue(set_aside[0].is_dir() and not build.exists() and not set_aside[1].exists())
        self.assertEqual([path for path in (bundle, copy, *host["leftovers"]) if not path.is_dir()], [])  # type: ignore[misc]
        self.assertEqual(removed, [])
        self.assert_untouched(host, written, still_there)
        self.assertIn("cleanup=stopped builds=0 bundles=0 broker_copies=0 images=0", result.stderr.splitlines())
        # It begins while the first bundle directory is set aside: the next one is not touched, and nothing is removed yet.
        host = self.host_with_releases()
        result, removed, written = self.import_on(host, AIQL_FAKE_SWITCH_BEGINS=f"bundle {pending}")
        build, bundle, copy = host["unused_paths"]  # type: ignore[misc]
        self.assertEqual([path for path in set_aside if not path.is_dir()], [])
        self.assertTrue((opt / ".aiql-pruned-aiql-host-control-66666666").is_dir() and not bundle.exists())
        self.assertTrue(copy.is_dir() and (opt / "aiql-host-control-99999999.AbCd12").is_dir())
        self.assertEqual(removed, [])
        self.assert_untouched(host, written, still_there)
        self.assertIn("cleanup=stopped builds=0 bundles=0 broker_copies=0 images=0", result.stderr.splitlines())
        # It begins while the directories set aside are removed: no Host Broker copy is moved.
        host = self.host_with_releases()
        result, removed, written = self.import_on(host, AIQL_FAKE_SWITCH_BEGINS=f"sweep {pending}")
        self.assertTrue(host["unused_paths"][2].is_dir() and host["leftovers"][3].is_dir())  # type: ignore[index]
        self.assertEqual(removed, [])
        self.assert_untouched(host, written, still_there)
        self.assertIn("cleanup=stopped builds=2 bundles=3 broker_copies=0 images=0", result.stderr.splitlines())
        # It begins while the first image is removed: the second stays.
        host = self.host_with_releases()
        result, removed, written = self.import_on(host, AIQL_FAKE_SWITCH_BEGINS=f"image {pending}")
        self.assertEqual(removed, ["aiql-paper-runtime:" + "6" * 12])
        self.assert_untouched(host, written, still_there)
        self.assertIn("cleanup=stopped builds=2 bundles=3 broker_copies=2 images=1", result.stderr.splitlines())
        # A switch finished meanwhile and Paper's pointer names another image: no image is compared against the old one.
        host = self.host_with_releases()
        result, removed, written = self.import_on(host, AIQL_FAKE_POINTER_MOVES=str(self.tmp / "deployments" / "paper.current"))
        self.assertEqual(removed, [])
        self.assert_untouched(host, written, still_there)
        self.assertIn("cleanup=stopped builds=2 bundles=3 broker_copies=2 images=0", result.stderr.splitlines())

    def test_a_removal_cut_short_leaves_nothing_under_a_name_that_is_looked_up_again(self) -> None:
        host = self.host_with_releases()
        result, removed, written = self.import_on(host, AIQL_FAKE_REMOVAL_CUT_SHORT="6" * 8)
        build, bundle, copy = host["unused_paths"]  # type: ignore[misc]
        # The checkout, the bundle directory and the Host Broker copy were set aside before their
        # removal failed: upgrade-paired cannot find a checkout without its scripts by its record,
        # an import cannot reuse half a bundle directory, an install half a Host Broker copy.
        self.assertFalse(build.exists() or bundle.exists() or copy.exists())
        self.assertEqual([path for path in (build.parent / (".aiql-pruned-" + build.name), bundle.parent / (".aiql-pruned-" + bundle.name),
                                            copy.parent / (".pruned-" + copy.name)) if not path.is_dir()], [])
        self.assert_untouched(host, written, ("current", "previous", "live", "waiting"))
        self.assertIn("cleanup=done builds=1 bundles=2 broker_copies=1 images=2", result.stderr.splitlines())

    def test_an_import_goes_on_when_git_still_has_its_checkout_on_record(self) -> None:
        # A cleanup that stopped after it set checkouts aside left them on git's record. One of
        # them is the checkout of the commit imported now, whose earlier import never finished.
        image_sha, bundle_sha = self.fixtures()
        build = self.tmp / "opt" / f"aiql-paper-build-{COMMIT[:12]}"
        kept = self.tmp / "opt" / ("aiql-paper-build-" + "4" * 12)
        kept.mkdir()
        self.worktrees.write_text(f"{build}\n{kept}\n")
        result = self.run_deploy("import-release", self.request(image_sha, bundle_sha), ancestors=f"{COMMIT}..origin/main")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((build / "agent-build.json").is_file())
        # git forgot only the checkout that was gone.
        self.assertEqual(self.worktrees.read_text().splitlines(), [str(kept), str(build)])

    def test_a_command_that_fails_inside_the_cleanup_does_not_fail_the_import(self) -> None:
        # No bundle directory can be named: none is touched, the rest is cleaned and the import goes on.
        host = self.host_with_releases()
        result, removed, written = self.import_on(host, AIQL_FAKE_BASENAME_FAILS="aiql-host-control-")
        self.assertTrue(host["unused_paths"][1].is_dir())  # type: ignore[index]
        self.assert_untouched(host, written, ("current", "previous", "live", "waiting"))
        self.assertIn("cleanup=done builds=2 bundles=0 broker_copies=2 images=2", result.stderr.splitlines())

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


HOME_ENTRY = ROOT / "deploy/home-host/aiql-agent-host-command"


JOB_CHECK = ROOT / "deploy/home-host/aiql-runner-job-check.sh"


class HomeEntryTests(unittest.TestCase):
    """The home host's sudo entry keeps the SSM document's list and rules."""

    def run_entry(self, *args: str, unit_state: str = "", built: bool = False,
                  extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as directory:
            stub = Path(directory)
            for name in ("aiql-agent-paper", "aiql-agent-deploy", "systemd-run", "journalctl"):
                # Each stub prints its arguments and the environment variables it was given beyond the clean set.
                (stub / name).write_text(f'#!/bin/bash\necho "{name} $*"\nenv | grep -vE "^(PATH|HOME|LANG|PWD|SHLVL|_)=" | sed "s/^/env:/"\n')
                (stub / name).chmod(0o755)
            (stub / "systemctl").write_text(f'#!/bin/bash\ncase "$1" in show) echo "{unit_state}" ;; *) echo "systemctl $*" >&2 ;; esac\n')
            (stub / "systemctl").chmod(0o755)
            record = stub / "opt" / f"aiql-paper-build-{COMMIT[:12]}"
            if built:
                record.mkdir(parents=True)
                (record / "agent-build.json").write_text('{"status":"built"}\n')
            script = stub / "entry"
            text = HOME_ENTRY.read_text(encoding="utf-8").replace("/usr/local/bin/", f"{stub}/").replace("/opt/", f"{stub}/opt/")
            text = text.replace("export PATH=", f"export PATH={stub}:")
            script.write_text(text)
            env = {"PATH": os.environ["PATH"], "TZ": "UTC", "LC_ALL": "C", **(extra_env or {})}
            return subprocess.run(["bash", str(script), *args], capture_output=True, text=True, timeout=10, env=env)

    def test_actions_run_with_a_clean_environment(self) -> None:
        result = self.run_entry("status", extra_env={"GITHUB_TOKEN": "x"})
        self.assertEqual(result.stdout, "aiql-agent-paper status\n")

    def test_build_release_runs_detached_and_reports_its_state(self) -> None:
        started = self.run_entry("build-release", COMMIT)
        self.assertEqual(started.returncode, 0, started.stderr)
        lines = started.stdout.splitlines()
        self.assertEqual(json.loads(lines[0])["status"], "started")
        self.assertTrue(lines[1].startswith(f"systemd-run --quiet --unit aiql-build-release-{COMMIT[:12]} "), lines[1])
        self.assertIn(f"aiql-agent-deploy build-release {COMMIT}", lines[1])
        self.assertIn("--property=OOMScoreAdjust=1000", lines[1])
        self.assertIn("--property=RuntimeMaxSec=5400", lines[1])
        building = self.run_entry("build-release", COMMIT, unit_state="active")
        self.assertEqual(json.loads(building.stdout)["status"], "building")
        failed = self.run_entry("build-release", COMMIT, unit_state="failed")
        self.assertEqual((failed.returncode, json.loads(failed.stdout.splitlines()[0])["status"]), (1, "failed"))
        done = self.run_entry("build-release", COMMIT, built=True, unit_state="active")
        self.assertEqual(done.stdout, '{"status":"built"}\n')
        for bad in (COMMIT[:39], COMMIT.upper(), COMMIT + "x"):
            self.assertEqual(self.run_entry("build-release", bad).returncode, 2, bad)

    def test_the_runner_takes_only_the_owners_host_command_job_on_main(self) -> None:
        good = {"GITHUB_REPOSITORY": "hauwei1108/ai-quant-lab", "GITHUB_REPOSITORY_ID": "1313810062",
                "GITHUB_WORKFLOW_REF": "hauwei1108/ai-quant-lab/.github/workflows/host-command.yml@refs/heads/main",
                "GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_ACTOR_ID": "56538181",
                "GITHUB_JOB": "send-home"}
        role = (ROOT / "deploy/aws-access/github-host-command-role.yaml").read_text(encoding="utf-8")
        for value in ("56538181", "1313810062"):
            self.assertIn(f'Default: "{value}"', role)
        check = lambda env: subprocess.run(["bash", str(JOB_CHECK)], env={"PATH": os.environ["PATH"], **env}, capture_output=True, text=True, timeout=10)
        self.assertEqual(check(good).returncode, 0)
        for key, value in (("GITHUB_WORKFLOW_REF", "hauwei1108/ai-quant-lab/.github/workflows/host-command.yml@refs/heads/x"),
                           ("GITHUB_WORKFLOW_REF", "hauwei1108/ai-quant-lab/.github/workflows/other.yml@refs/heads/main"),
                           ("GITHUB_REF", "refs/heads/x"), ("GITHUB_EVENT_NAME", "push"), ("GITHUB_ACTOR_ID", "1"),
                           ("GITHUB_JOB", "send"), ("GITHUB_REPOSITORY_ID", "2"), ("GITHUB_REPOSITORY", "someone/ai-quant-lab")):
            with self.subTest(key=key, value=value):
                self.assertEqual(check({**good, key: value}).returncode, 1)
        missing = dict(good)
        del missing["GITHUB_ACTOR_ID"]
        self.assertEqual(check(missing).returncode, 1)
        # The workflow's home job is the one the check names.
        workflow = (ROOT / ".github/workflows/host-command.yml").read_text(encoding="utf-8")
        self.assertIn("  send-home:\n    if: inputs.host == 'home'\n    runs-on: [aiql-home]\n", workflow)
        setup = (ROOT / "deploy/home-host/setup-home-host.sh").read_text(encoding="utf-8")
        self.assertIn("Environment=ACTIONS_RUNNER_HOOK_JOB_STARTED=/usr/local/sbin/aiql-runner-job-check.sh", setup)
        self.assertNotIn("--disableupdate", setup)
        self.assertNotIn("--token", setup)
        self.assertNotIn('ACTIONS_RUNNER_INPUT_TOKEN="$token" ./config.sh', setup)
        self.assertIn('    export ACTIONS_RUNNER_INPUT_TOKEN="$token"\n', setup)
        self.assertRegex(setup, r"image=moby/buildkit:v[0-9.]+@sha256:[0-9a-f]{64}")
        for line in ("[automount]\\nenabled=false", "[interop]\\nenabled=false\\nappendWindowsPath=false", "[user]\\ndefault="):
            self.assertIn(line, setup)

    def test_the_list_is_the_documents_list_with_a_local_build_instead_of_imports(self) -> None:
        template = TEMPLATE.read_text(encoding="utf-8")
        values = template[template.index("allowedValues:", template.index("AgentPaperOpsDocument:")):template.index("          argument:", template.index("AgentPaperOpsDocument:"))]
        allowed = {line.strip()[2:] for line in values.splitlines() if line.strip().startswith("- ")}
        self.assertIn("bot-status", allowed)
        text = HOME_ENTRY.read_text(encoding="utf-8")
        routed = set()
        for match in re.finditer(r"^  ([a-z|-]+)\)", text, re.M):
            routed.update(match.group(1).split("|"))
        self.assertEqual(routed, (allowed - {"research-export", "research-import", "import-release", "import-dashboard"}) | {"build-release"})
        for owner_only in ("stage-live", "refresh-secrets", "install-host-broker", "bootstrap", "bootstrap-host", "validate-shioaji",
                           "start", "run-host-tool", "line-notify", "portfolio-recover", "release-dashboard"):
            refused = self.run_entry(owner_only, "x")
            self.assertEqual((refused.returncode, refused.stdout), (2, ""), owner_only)

    def test_actions_route_with_the_documents_argument_rules(self) -> None:
        self.assertEqual(self.run_entry("status").stdout, "aiql-agent-paper status\n")
        self.assertEqual(self.run_entry("status", "x").returncode, 2)
        self.assertIn(f"aiql-agent-deploy build-release {COMMIT}\n", self.run_entry("build-release", COMMIT).stdout)
        self.assertEqual(self.run_entry("build-release").returncode, 2)
        self.assertEqual(self.run_entry("logs", "paper:50").stdout, "aiql-agent-paper logs paper 50\n")
        self.assertEqual(self.run_entry("bot-start", "d1-opening-weakness").stdout, "aiql-agent-paper bot-start d1-opening-weakness\n")
        self.assertEqual(self.run_entry("bot-status").stdout, "aiql-agent-paper bot-status\n")
        for argument in ("a;id", "a b", "$(id)", "x" * 601):
            refused = self.run_entry("timeline", argument)
            self.assertEqual((refused.returncode, refused.stdout), (2, ""), argument)
        self.assertEqual(self.run_entry("status", "", "extra").returncode, 2)
        self.assertEqual(self.run_entry("import-release", COMMIT + ":e30").returncode, 2)


if __name__ == "__main__":
    unittest.main()
