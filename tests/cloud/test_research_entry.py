from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import pathlib
import subprocess
import tarfile
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
ENTRY = ROOT / "deploy/research-host/aiql-research-entry"
HOST = "ai-quant-lab-artifactbucket-rmywyeyqr838.s3.ap-east-2.amazonaws.com"


def encode(value: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")


def url(kind: str, batch: str) -> str:
    return f"https://{HOST}/transfers/research/{kind}/{batch}/{kind}.tar.gz?X-Amz-Signature=abc&X-Amz-Expires=600"


class ResearchEntryTests(unittest.TestCase):
    """The research host entry, with docker, curl and shutdown replaced by recording fakes."""

    def setUp(self) -> None:
        self.work = pathlib.Path(tempfile.mkdtemp())
        self.base = self.work / "base"
        (self.base / "etc").mkdir(parents=True)
        self.bin = self.work / "bin"
        self.bin.mkdir()
        self.calls = self.work / "calls"
        self.running = self.work / "running"
        self.running.write_text("")
        self.fixture = self.work / "fixture.tar.gz"
        # docker ps prints the running list; docker image inspect prints AIQL_FAKE_INSPECT; buildx writes a
        # bundle only for a local output; docker run records its args and writes a Run file.
        self.fake("docker", f"""#!/bin/bash
echo "docker $*" >> {self.calls}
case "$1" in
  ps) if [ "${{@: -1}}" = "label=research-job=ai-quant-lab" ]; then grep job {self.running} || true; else cat {self.running}; fi ;;
  image) [ "$2" = inspect ] && echo "${{AIQL_FAKE_INSPECT:-}}"; exit 0 ;;
  buildx) d=; for a in "$@"; do case "$a" in type=local,dest=*) d=${{a#type=local,dest=}};; esac; done
          [ -z "$d" ] || {{ mkdir -p "$d"; echo bundle > "$d/host-control.tar.gz"; }} ;;
  save) echo image-bytes ;;
  run) for a in "$@"; do case "$a" in type=bind,source=*,target=/opt/aiql/workspace/backtests/runs) d=${{a#type=bind,source=}}; d=${{d%%,target=*}};; esac; done
       echo '{{"run_id":"bt-0123456789abcdef0123"}}' > "$d/bt-0123456789abcdef0123.json"; echo tool-output; exit 3 ;;
esac
""")
        self.fake("shutdown", f'#!/bin/bash\necho "shutdown $*" >> {self.calls}\n')
        self.fake("curl", f"""#!/bin/bash
echo "curl $*" >> {self.calls}
while [ $# -gt 0 ]; do case "$1" in -o) cp {self.fixture} "$2"; shift 2;; -T) cp "$2" {self.work}/uploaded.tar.gz; cp "$2" "{self.work}/put-${{2##*/}}"; shift 2;; *) shift;; esac; done
""")
        self.fake("chown", "#!/bin/bash\nexit 0\n")
        # sync-data keeps 10 GiB spare on the shared disk; a CI runner may have less, so df reports plenty here.
        self.fake("df", "#!/bin/bash\nprintf 'Filesystem 1024-blocks Used Available Capacity Mounted on\\n/dev/fake 104857600 0 104857600 0%% /\\n'\n")
        self.fake("install", '#!/bin/bash\nargs=(); while [ $# -gt 0 ]; do case "$1" in -o|-g) shift 2;; *) args+=("$1"); shift;; esac; done\nexec /usr/bin/install "${args[@]}"\n')

    def fake(self, name: str, body: str) -> None:
        path = self.bin / name
        path.write_text(body)
        path.chmod(0o755)

    def run_entry(self, *args: str) -> tuple[int, dict, str]:
        environment = {**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}", "AIQL_RESEARCH_BASE": str(self.base),
                       "AIQL_RESEARCH_SHUTDOWN": str(self.bin / "shutdown"),
                       "AIQL_RESEARCH_BINFMT": str(self.work / "qemu-aarch64")}
        result = subprocess.run(["bash", str(ENTRY), *args], capture_output=True, text=True, env=environment, timeout=60)
        lines = result.stdout.strip().splitlines()
        return result.returncode, json.loads(lines[-1]) if lines else {}, result.stderr

    def calls_text(self) -> str:
        return self.calls.read_text() if self.calls.exists() else ""

    def market_archive(self, members: dict[str, bytes], symlink: str | None = None) -> str:
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            for name, content in members.items():
                info = tarfile.TarInfo(name)
                info.size = len(content)
                archive.addfile(info, io.BytesIO(content))
            if symlink:
                info = tarfile.TarInfo(symlink)
                info.type = tarfile.SYMTYPE
                info.linkname = "/etc/passwd"
                archive.addfile(info)
        self.fixture.write_bytes(buffer.getvalue())
        return hashlib.sha256(buffer.getvalue()).hexdigest()

    def test_status_works_on_a_fresh_host(self) -> None:
        code, result, stderr = self.run_entry("status")
        self.assertEqual((code, result.get("status")), (0, "ok"), stderr)
        self.assertEqual((result["batches"], result["data_batches"], result["running_jobs"]), ("", "", 0))

    def test_unknown_actions_and_malformed_arguments_are_refused(self) -> None:
        for args in (["shell"], ["status", "x"], ["prepare", "main"], ["sync-data", "B/../x:abc"], ["run-tool", "b1"],
                     ["upload-runs", "b1"], ["cleanup", "../etc"]):
            code, result, _ = self.run_entry(*args)
            self.assertNotEqual(code, 0, args)
            self.assertEqual(result["status"], "failed", args)

    def test_transfer_urls_must_be_the_batch_key_of_the_project_bucket(self) -> None:
        digest = self.market_archive({"market/a.json": b"{}"})
        for bad in (url("data", "other"), url("runs", "d1"), "https://example.com/transfers/research/data/d1/data.tar.gz?X-Amz-Signature=a",
                    f"https://{HOST}/transfers/research/data/d1/data.tar.gz"):
            code, result, _ = self.run_entry("sync-data", "d1:" + encode({"schema_version": 1, "url": bad, "sha256": digest}))
            self.assertEqual((code, result.get("error_code")), (1, "argument_invalid"), bad)
        self.assertNotIn("curl", self.calls_text())

    def test_sync_data_checks_the_digest_and_refuses_anything_but_market_files(self) -> None:
        digest = self.market_archive({"market/finmind/TX/2026.json": b'{"rows":1}'})
        code, result, _ = self.run_entry("sync-data", "d1:" + encode({"schema_version": 1, "url": url("data", "d1"), "sha256": "0" * 64}))
        self.assertEqual(result["error_code"], "sha256_mismatch")
        self.assertFalse((self.base / "data/d1").exists())
        code, result, _ = self.run_entry("sync-data", "d1:" + encode({"schema_version": 1, "url": url("data", "d1"), "sha256": digest}))
        self.assertEqual((code, result.get("status"), result.get("files")), (0, "synced", 1), result)
        self.assertEqual((self.base / "data/d1/market/finmind/TX/2026.json").read_text(), '{"rows":1}')
        for members, link in (({"etc/passwd": b"x"}, None), ({"market/../../x": b"x"}, None), ({"market/a": b"x"}, "market/link")):
            digest = self.market_archive(members, link)
            code, result, _ = self.run_entry("sync-data", "d2:" + encode({"schema_version": 1, "url": url("data", "d2"), "sha256": digest}))
            self.assertEqual(result.get("error_code"), "archive_invalid", members)
            self.assertFalse((self.base / "data/d2").exists())

    def test_run_tool_runs_an_isolated_labelled_container_and_rearms_the_idle_stop_only_when_nothing_runs(self) -> None:
        (self.base / "data/d1").mkdir(parents=True)
        (self.base / "etc/current-image").write_text("aiql-research-runtime:abc\n")
        request = encode({"schema_version": 1, "tool": "backtest", "arguments": ["coverage"]})
        code, result, _ = self.run_entry("run-tool", f"b1:d1:{request}")
        self.assertEqual((code, result["status"], result["exit_code"]), (0, "failed", 3))
        self.assertIn("tool-output", result["stdout"])
        calls = self.calls_text()
        run = next(line for line in calls.splitlines() if line.startswith("docker run"))
        for expected in ("--rm", "--pull never", "--label research-job=ai-quant-lab", "--network none", "--memory 8g", "--cpus 2",
                         "--cap-drop ALL", "AIQL_ENVIRONMENT=development", f"source={self.base}/data/d1,target=/opt/aiql/workspace/data",
                         f"aiql-research-runtime:abc quant-cloud-tool --request {request}"):
            self.assertIn(expected, run)
        self.assertNotIn("secrets", run)
        self.assertLess(calls.index("shutdown -c"), calls.index("docker run"))
        self.assertIn("shutdown -h +60", calls.split("docker run", 1)[1])
        # Another project's container still running: the idle stop stays cancelled.
        self.calls.unlink()
        self.running.write_text("crypto-container\n")
        self.run_entry("run-tool", f"b1:d1:{request}")
        self.assertIn("shutdown -c", self.calls_text())
        self.assertNotIn("shutdown -h", self.calls_text())

    def test_upload_runs_sends_only_flat_run_files(self) -> None:
        runs = self.base / "batches/b1/runs"
        runs.mkdir(parents=True)
        (runs / "bt-0123456789abcdef0123.json").write_text('{"run_id":"bt-0123456789abcdef0123"}')
        (runs / "notes.txt").write_text("x")
        code, result, _ = self.run_entry("upload-runs", "b1:" + encode({"schema_version": 1, "url": url("runs", "b1")}))
        self.assertEqual((code, result["status"], result["runs"]), (0, "uploaded", 1))
        uploaded = self.work / "uploaded.tar.gz"
        self.assertEqual(result["sha256"], hashlib.sha256(uploaded.read_bytes()).hexdigest())
        with tarfile.open(uploaded) as archive:
            self.assertEqual(archive.getnames(), ["runs/bt-0123456789abcdef0123.json"])

    def paper_build(self, commit: str, **change: str) -> str:
        prefix = f"https://{HOST}/transfers/paper/builds/{commit[:12]}/"
        value = {"schema_version": 1, "image_url": prefix + "runtime-image.tar.gz?X-Amz-Signature=s",
                 "bundle_url": prefix + "host-control.tar.gz?X-Amz-Signature=s", **change}
        return f"{commit}:{encode(value)}"

    def test_build_paper_builds_arm64_on_main_and_uploads_both_archives(self) -> None:
        commit = "a" * 40
        other = f"https://{HOST}/transfers/paper/builds/{'b' * 12}/runtime-image.tar.gz?X-Amz-Signature=s"
        for argument in (self.paper_build("a" * 39), self.paper_build(commit, image_url=other), "a" * 39,
                         self.paper_build(commit, bundle_url=url("runs", "b1")), self.paper_build(commit, extra="x")):
            code, result, _ = self.run_entry("build-paper", argument)
            self.assertEqual((code, result.get("error_code")), (1, "argument_invalid"), argument)
        self.assertEqual(self.calls_text(), "")
        # Emulation lost at the last stop is registered again from the pinned image only.
        code, result, _ = self.run_entry("build-paper", self.paper_build(commit))
        self.assertEqual(result.get("error_code"), "arm64_emulation_missing")
        self.assertIn("docker run --rm --privileged tonistiigi/binfmt:qemu-v10.2.3@sha256:", self.calls_text())
        self.assertIn("--install arm64", self.calls_text())
        self.assertNotIn("git", self.calls_text())
        (self.work / "qemu-aarch64").write_text("enabled\n")
        # runuser runs the command as given; git's worktree add makes a checkout whose build script prints the image.
        self.fake("runuser", '#!/bin/bash\nwhile [ "$1" != -- ]; do shift; done; shift; exec "$@"\n')
        self.fake("git", f"""#!/bin/bash
echo "git $*" >> {self.calls}
case "$3" in
  merge-base) [ "$AIQL_ON_MAIN" = yes ] ;;
  worktree) if [ "$4" = add ]; then mkdir -p "$7/scripts"; printf '%s\\n' 'echo "{{\\"image_id\\":\\"sha256:{"c" * 64}\\",\\"source_sha\\":\\"{commit}\\",\\"source_dirty\\":false,\\"platform\\":\\"$2\\"}}"' > "$7/scripts/build-runtime-image.sh"; fi ;;
esac
""")
        os.environ["AIQL_ON_MAIN"] = "no"
        self.addCleanup(os.environ.pop, "AIQL_ON_MAIN", None)
        code, result, _ = self.run_entry("build-paper", self.paper_build(commit))
        self.assertEqual(result.get("error_code"), "commit_not_on_main")
        os.environ["AIQL_ON_MAIN"] = "yes"
        # Earlier builds' worktrees and bundle directories are removed first: the
        # shared disk filled up on 2026-11-09 after a week of kept builds.
        stale = self.base / f"paper-builds/{'b' * 12}"
        (stale / "scripts").mkdir(parents=True)
        (self.base / f"paper-builds/{'b' * 12}.out/bundle").mkdir(parents=True)
        # A build outlasts a presigned URL: the commit alone builds and keeps the archives.
        code, result, stderr = self.run_entry("build-paper", commit)
        self.assertEqual((code, result.get("status")), (0, "built"), stderr)
        self.assertFalse(stale.exists())
        self.assertFalse((self.base / f"paper-builds/{'b' * 12}.out").exists())
        self.assertFalse((self.base / f"paper-builds/{commit[:12]}").exists(), "this build's worktree was kept")
        self.assertEqual((result["source_sha"], result["image_id"], result["platform"]), (commit, "sha256:" + "c" * 64, "linux/arm64"))
        self.assertEqual(result["bundle_sha256"], hashlib.sha256(b"bundle\n").hexdigest())
        out = self.base / f"paper-builds/{commit[:12]}.out"
        self.assertEqual(result["image_sha256"], hashlib.sha256((out / "runtime-image.tar.gz").read_bytes()).hexdigest())
        calls = self.calls_text()
        self.assertNotIn("curl", calls)
        self.assertIn(f"worktree add --quiet --detach {self.base}/paper-builds/{commit[:12]} {commit}", calls)
        self.assertIn("docker buildx build --platform linux/arm64 --target host-control", calls)
        self.assertIn(f"docker save aiql-paper-runtime:{commit[:12]}", calls)
        self.assertIn(f"docker image rm aiql-paper-runtime:{commit[:12]}", calls)
        self.assertLess(calls.index("shutdown -c"), calls.index("docker buildx"))
        self.assertIn("shutdown -h +60", calls.split("docker save", 1)[1])
        after_save = calls.split("docker save", 1)[1]
        self.assertIn(f"worktree remove --force {self.base}/paper-builds/{commit[:12]}", after_save)
        self.assertIn("docker builder prune -f --keep-storage 8GB", after_save)
        # With fresh URLs it uploads the kept build without building again, then drops the archive.
        self.calls.unlink()
        code, uploaded, stderr = self.run_entry("build-paper", self.paper_build(commit))
        self.assertEqual((code, uploaded.get("status")), (0, "uploaded"), stderr)
        self.assertEqual({k: v for k, v in uploaded.items() if k != "status"}, {k: v for k, v in result.items() if k != "status"})
        self.assertNotIn("docker buildx", self.calls_text())
        self.assertEqual(hashlib.sha256((self.work / "put-runtime-image.tar.gz").read_bytes()).hexdigest(), result["image_sha256"])
        self.assertFalse((out / "runtime-image.tar.gz").exists())
        self.assertFalse((out / "result.json").exists())

    def dashboard_build(self, commit: str, **change: str) -> str:
        value = {"schema_version": 1, "image_url": f"https://{HOST}/transfers/paper/builds/{commit[:12]}/dashboard-image.tar.gz?X-Amz-Signature=s", **change}
        return f"{commit}:{encode(value)}"

    def test_build_dashboard_builds_the_arm64_dashboard_on_main_and_uploads_it(self) -> None:
        commit = "a" * 40
        prefix = f"https://{HOST}/transfers/paper/builds/"
        for argument in (self.dashboard_build("a" * 39), "a" * 39, self.dashboard_build(commit, extra="x"),
                         self.dashboard_build(commit, image_url=prefix + "b" * 12 + "/dashboard-image.tar.gz?X-Amz-Signature=s"),
                         self.dashboard_build(commit, image_url=prefix + commit[:12] + "/runtime-image.tar.gz?X-Amz-Signature=s"),
                         self.dashboard_build(commit, image_url=prefix + commit[:12] + "/dashboard-image.tar.gz")):
            code, result, _ = self.run_entry("build-dashboard", argument)
            self.assertEqual((code, result.get("error_code")), (1, "argument_invalid"), argument)
        self.assertEqual(self.calls_text(), "")
        (self.work / "qemu-aarch64").write_text("enabled\n")
        self.fake("runuser", '#!/bin/bash\nwhile [ "$1" != -- ]; do shift; done; shift; exec "$@"\n')
        self.fake("git", f"""#!/bin/bash
echo "git $*" >> {self.calls}
case "$3" in
  merge-base) [ "$AIQL_ON_MAIN" = yes ]; exit ;;
  worktree) [ "$4" = add ] && mkdir -p "$7" ;;
esac
exit 0
""")
        self.addCleanup(os.environ.pop, "AIQL_ON_MAIN", None)
        self.addCleanup(os.environ.pop, "AIQL_FAKE_INSPECT", None)
        os.environ["AIQL_ON_MAIN"] = "no"
        code, result, _ = self.run_entry("build-dashboard", commit)
        self.assertEqual(result.get("error_code"), "commit_not_on_main")
        os.environ["AIQL_ON_MAIN"] = "yes"
        # Anything but an arm64 image labelled as the Dashboard is not kept.
        for inspected in (f"sha256:{'c' * 64} runtime linux/arm64", f"sha256:{'c' * 64} dashboard linux/amd64", "sha256:x dashboard linux/arm64"):
            os.environ["AIQL_FAKE_INSPECT"] = inspected
            code, result, _ = self.run_entry("build-dashboard", commit)
            self.assertEqual(result.get("error_code"), "image_build_failed", inspected)
        os.environ["AIQL_FAKE_INSPECT"] = f"sha256:{'c' * 64} dashboard linux/arm64"
        self.calls.unlink()
        code, result, stderr = self.run_entry("build-dashboard", commit)
        self.assertEqual((code, result.get("status")), (0, "built"), stderr)
        self.assertEqual((result["source_sha"], result["image_id"], result["image_tag"], result["platform"]),
                         (commit, "sha256:" + "c" * 64, f"aiql-dashboard:{commit[:12]}", "linux/arm64"))
        out = self.base / f"dashboard-builds/{commit[:12]}.out"
        self.assertEqual(result["image_sha256"], hashlib.sha256((out / "dashboard-image.tar.gz").read_bytes()).hexdigest())
        calls = self.calls_text()
        self.assertIn(f"worktree add --quiet --detach {self.base}/dashboard-builds/{commit[:12]} {commit}", calls)
        self.assertIn(f"docker buildx build --load --platform linux/arm64 --target dashboard --tag aiql-dashboard:{commit[:12]}", calls)
        self.assertIn(f"docker image rm aiql-dashboard:{commit[:12]}", calls)
        self.assertNotIn("curl", calls)
        self.assertLess(calls.index("shutdown -c"), calls.index("docker buildx"))
        # The Paper build of the same commit is untouched.
        self.assertFalse((self.base / "paper-builds").exists())
        self.calls.unlink()
        code, uploaded, stderr = self.run_entry("build-dashboard", self.dashboard_build(commit))
        self.assertEqual((code, uploaded.get("status")), (0, "uploaded"), stderr)
        self.assertEqual({k: v for k, v in uploaded.items() if k != "status"}, {k: v for k, v in result.items() if k != "status"})
        self.assertNotIn("docker buildx", self.calls_text())
        self.assertEqual(hashlib.sha256((self.work / "put-dashboard-image.tar.gz").read_bytes()).hexdigest(), result["image_sha256"])
        self.assertFalse((out / "dashboard-image.tar.gz").exists())
        self.assertFalse((out / "result.json").exists())

    def test_document_runs_only_the_entry_with_an_allowlisted_action(self) -> None:
        template = (ROOT / "deploy/aws-research/template.yaml").read_text(encoding="utf-8")
        self.assertIn("Name: !Sub ${ProjectName}-research", template)
        self.assertIn('allowedPattern: "^[A-Za-z0-9_.:/=-]*$"', template)
        self.assertIn('exec /opt/ai-quant-lab-research/bin/aiql-research-entry "$action"', template)
        self.assertIn("'  prepare|build-paper|build-dashboard|sync-data|run-tool|upload-runs|cleanup) test -n", template)
        # SendCommand cannot tie this document to the research host: it refuses a host with the Paper control.
        self.assertLess(template.index("test ! -e /usr/local/bin/aiql-agent-paper"), template.index("case \"$action\" in"))
        for never in ("/opt/crypto-quant-lab", "cql-live", "secrets", "AWS::IAM::"):
            self.assertNotIn(never, template, never)
        access = (ROOT / "deploy/aws-access/codex-development-access.yaml").read_text(encoding="utf-8")
        allowlist = access[access.index("Sid: F1HostCommands"):access.index("# Floor 2:")]
        self.assertIn("document/${ProjectName}-research\n", allowlist)
        self.assertIn("instance/${ResearchHostInstanceId}\n", allowlist)


if __name__ == "__main__":
    unittest.main()
