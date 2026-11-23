"""Every broker and risk subcommand, cloud-operations action and workflow file
must be classified in the guard table, and every table entry must still exist.

Sources of truth are read directly: the real argparse parser returned by each
CLI's build_parser() (introspected in a subprocess, aliases and nested
subparsers included, with an AST scan as a cross-check), the
cloud-operations.yml workflow_dispatch action options (PyYAML when available,
otherwise a comment-tolerant parser), and the workflow directory listing. A
new command, action or workflow fails CI until it is classified in
.claude/hooks/guard.py.
"""

from __future__ import annotations

import ast
import base64
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
VALID_CLASSES = {"G0", "PASS", "ASK", "DENY"}

# Runs in a separate interpreter so CLI module side effects never reach the test process.
INTROSPECT = r"""
import argparse, importlib.util, json, sys
spec = importlib.util.spec_from_file_location("aiql_cli_introspect", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
names = []
def walk(parser, prefix):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, sub in action.choices.items():
                names.append((prefix + " " + name).strip())
                walk(sub, (prefix + " " + name).strip())
parser = module.build_parser()
walk(parser, "")
top_options = [option for action in parser._actions
               if action.option_strings and not isinstance(action, argparse._HelpAction)
               for option in action.option_strings]
sys.stdout.write(json.dumps({"names": names, "top_options": top_options, "shioaji": "shioaji" in sys.modules}))
"""


def load_guard():
    spec = importlib.util.spec_from_file_location("aiql_guard_coverage", REPO / ".claude" / "hooks" / "guard.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def argparse_subcommands(path: Path) -> list:
    """Names passed to <subparsers>.add_parser(...) inside build_parser()."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    build = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "build_parser")
    holders = set()
    for node in ast.walk(build):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            func = node.value.func
            if isinstance(func, ast.Attribute) and func.attr == "add_subparsers":
                holders.update(target.id for target in node.targets if isinstance(target, ast.Name))
    names = []
    for node in ast.walk(build):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "add_parser"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id in holders
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            names.append(node.args[0].value)
    return names


def introspect(path: Path) -> dict:
    """Subcommand names and top-level options of the parser that build_parser() really returns."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SHIOAJI_", "FINMIND_", "OPENAI_", "AWS_"))}
    env.update({"SHIOAJI_API_KEY": "fake-introspection-key", "SHIOAJI_SECRET_KEY": "fake-introspection-secret",
                "FINMIND_TOKEN": "fake-introspection-token"})
    result = subprocess.run([sys.executable, "-I", "-B", "-c", INTROSPECT, str(path)], capture_output=True,
                            env=env, timeout=120, cwd=str(REPO))
    if result.returncode != 0:
        raise AssertionError("introspecting %s failed: %s" % (path.name, result.stderr.decode("utf-8", "replace")[-2000:]))
    data = json.loads(result.stdout.decode("utf-8"))
    if data["shioaji"]:
        raise AssertionError("%s imported the Shioaji SDK at build_parser() time" % path.name)
    return data


def introspected_subcommands(path: Path) -> list:
    """Every subcommand name of the parser that build_parser() really returns."""
    return introspect(path)["names"]


# Keys that let a workflow change a deployed system or reach credentials. A workflow the guard classifies PASS
# (dispatched without objection) must have none of them (round 3, R3-COV-3).
_SECRET_REF_RE = re.compile(r"\$\{\{[^}]*\bsecrets\b|^\s*secrets\s*:", re.M)
_REUSABLE_RE = re.compile(r"^\s*(?:-\s*)?uses\s*:\s*['\"]?([^'\"\s#]+)", re.M)


def pass_workflow_problems(text: str, workflows: dict) -> list:
    """Why a workflow cannot be classified PASS (read-only), or [] when it is read-only."""
    problems = []
    if _SECRET_REF_RE.search(text):
        problems.append("references secrets")
    if re.search(r"(?im)^\s*id-token\s*:\s*['\"]?write", text):
        problems.append("requests an OIDC token (id-token: write)")
    if re.search(r"(?im)^\s*permissions\s*:\s*['\"]?write-all", text) or re.search(
            r"(?im)^\s*(?:actions|attestations|checks|contents|deployments|discussions|issues|packages|pages|"
            r"pull-requests|repository-projects|security-events|statuses)\s*:\s*['\"]?write", text):
        problems.append("requests a write permission")
    for target in _REUSABLE_RE.findall(text):
        if ".github/workflows/" in target:
            name = target.rsplit("/", 1)[-1].split("@", 1)[0]
            if not target.startswith("./.github/workflows/") or workflows.get(name) != "PASS":
                problems.append("calls the workflow %s" % target)
    try:
        import yaml  # repo-guard.yml installs PyYAML 6.0.2
    except ImportError:
        yaml = None
    if yaml is not None:
        doc = yaml.safe_load(text) or {}
        for name, job in (doc.get("jobs") or {}).items():
            if isinstance(job, dict) and job.get("environment") is not None:
                problems.append("job %s uses a deployment environment" % name)
    elif re.search(r"(?m)^ {4}environment\s*:", text):
        problems.append("a job uses a deployment environment")
    return problems


def cloud_operations_options_fallback(text: str) -> list:
    """workflow_dispatch.inputs.action.options without PyYAML.

    Skips comment and blank lines, and stops only when the indentation drops back
    to the `options:` key or above, so a comment between options cannot hide one.
    """
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if re.match(r"^\s*workflow_dispatch:\s*$", line))
    action = next(i for i in range(start, len(lines)) if re.match(r"^\s+action:\s*$", lines[i]))
    options = next(i for i in range(action, len(lines)) if re.match(r"^\s+options:", lines[i]))
    inline = re.match(r"^\s+options:\s*\[(.*)\]\s*$", lines[options])
    if inline:
        return [item.strip().strip("'\"") for item in inline.group(1).split(",") if item.strip()]
    key_indent = len(lines[options]) - len(lines[options].lstrip())
    found = []
    for line in lines[options + 1:]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if len(line) - len(line.lstrip()) < key_indent or (len(line) - len(line.lstrip()) == key_indent and not stripped.startswith("-")):
            break
        match = re.match(r"^-\s+['\"]?([^'\"\s#]+)", stripped)
        if not match:
            break
        found.append(match.group(1))
    return found


def cloud_operations_actions(path: Path) -> list:
    """The workflow_dispatch `action` choice options."""
    text = path.read_text(encoding="utf-8")
    try:
        import yaml  # repo-guard.yml installs PyYAML 6.0.2
    except ImportError:
        return cloud_operations_options_fallback(text)
    doc = yaml.safe_load(text)
    on = doc.get("on", doc.get(True))
    return [str(option) for option in on["workflow_dispatch"]["inputs"]["action"]["options"]]


class CommandCoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.guard = load_guard()

    def assert_same(self, source: list, table: dict, label: str):
        self.assertEqual(len(source), len(set(source)), "%s has duplicate names" % label)
        missing = sorted(set(source) - set(table))
        stale = sorted(set(table) - set(source))
        self.assertFalse(missing, "%s not classified in guard.py: %s" % (label, missing))
        self.assertFalse(stale, "guard.py classifies %s that no longer exist: %s" % (label, stale))

    def check_cli(self, path: Path, table: dict, label: str, expected_count=None):
        names = introspected_subcommands(path)
        self.assertFalse([n for n in names if " " in n], "%s has nested subcommands the guard cannot classify" % label)
        if expected_count is not None:
            self.assertEqual(len(names), expected_count, names)
        self.assert_same(names, table, label)
        # Cross-check: every literal add_parser name inside build_parser() is also in the real parser.
        self.assertFalse(sorted(set(argparse_subcommands(path)) - set(names)), "%s AST and parser disagree" % label)

    def test_broker_subcommands(self):
        self.check_cli(REPO / "tools" / "broker" / "bin" / "broker.py", self.guard.BROKER_SUBCOMMANDS, "broker subcommands", 28)

    def test_risk_subcommands(self):
        self.check_cli(REPO / "tools" / "risk" / "bin" / "risk.py", self.guard.RISK_SUBCOMMANDS, "risk subcommands")

    def test_r3_cov_2_no_top_level_options(self):
        # The guard reads the first word after the launcher as the subcommand and treats any option before it as
        # unparseable. A top-level option that takes a value would shift the subcommand, so it must not exist.
        for path in (REPO / "tools" / "broker" / "bin" / "broker.py", REPO / "tools" / "risk" / "bin" / "risk.py"):
            with self.subTest(cli=path.name):
                self.assertEqual(introspect(path)["top_options"], [], "%s gained top-level options; teach "
                                 "guard.cli_invocation to skip them before classifying the subcommand" % path.name)

    def test_cloud_operations_workflow_is_retired(self):
        # cloud-operations.yml left with AWS on 2026-10-22; the Owner runs the
        # same actions with aiql-agent-paper on the Paper host. guard.py, which
        # that change did not edit, still classifies the retired dispatch forms;
        # GitHub refuses a dispatch of a workflow that does not exist.
        self.assertFalse((REPO / ".github" / "workflows" / "cloud-operations.yml").exists())
        self.assertGreaterEqual(len(self.guard.CLOUD_OPERATIONS_ACTIONS), 30)

    def test_action_fallback_parser_survives_comments(self):
        text = (
            "on:\n  workflow_dispatch:\n    inputs:\n      action:\n        type: choice\n        options:\n"
            "          - status\n\n          # live\n          - agent-paper-live-enable\n"
            "      environment:\n        type: string\n"
        )
        self.assertEqual(cloud_operations_options_fallback(text), ["status", "agent-paper-live-enable"])

    def test_workflow_files(self):
        # Every workflow file is classified. guard.py still lists the workflows
        # retired with AWS (2026-10-22); only those may be listed without a file.
        directory = REPO / ".github" / "workflows"
        names = sorted(path.name for path in directory.iterdir() if path.suffix in (".yml", ".yaml"))
        self.assertEqual(len(names), len(set(names)))
        self.assertFalse(sorted(set(names) - set(self.guard.WORKFLOWS)), "workflow files not classified in guard.py")
        retired = {"cloud-deploy.yml", "cloud-operations.yml", "cloud-runtime.yml", "dashboard-release.yml",
                   "infrastructure-change-set.yml", "live-runtime-promotion.yml", "paper-release.yml",
                   "runtime-security-probe.yml"}
        self.assertEqual(sorted(set(self.guard.WORKFLOWS) - set(names)), sorted(retired))
        for name in retired:
            self.assertFalse((directory / name).exists(), name)

    # 2026-11-18: that day's upgrade-paired argument was 407 characters and the input check stopped
    # at 200, so a release could only go through the AWS connector, which had expired that morning.
    # The paired upgrade now gets a shape check of its own; every other argument keeps the 200 bound,
    # which no presigned URL fits (the safety review found a token-less research-export or
    # upload-runs request would fit a plain 600 bound: 599 and 577 characters).
    TODAY_PAIRED = (
        "paper-aws-20261117-bots-68f4dc84/d8ddb65b3912716ed884d48bb9c37e6bc6c362fc294c68fd28b399559cf49e0b/"
        "51c5634fe850972793b7bf2d242cf460b50d0e7faedd6159f99911d361c71bf6/"
        "sha256:0e1329da7cb065135d98d3ad708c17f2c0602431201e5b5a0ca12cabb4fb4e0f/paper-aws-20261118-botdata-037820e3/"
        "sha256:a03c649546ae929d46705afbce7a5ab97646ea2a5b367d022b3b8ec53aa7b0f1/"
        "ff9c229c37c6173336aca26c16205c17f172ef88f983a6c03013a64011d79ebb"
    )

    def _host_command_input_cases(self):
        release, sha, image = "r" * 128, "a" * 64, "sha256:" + "b" * 64
        longest = "/".join([release, sha, sha, image, release, image, sha])
        self.assertEqual(len(self.TODAY_PAIRED), 407)
        self.assertEqual(len(longest), 596)
        blob = "eyJzY2hlbWFfdmVyc2lvbiI6MSwidXBsb2FkX3VybCI6Imh0dHBzOi8v" * 11  # base64url, like a request
        recover = sha + "/paper-aws-20261118-botdata-037820e3-20261118T055012Z.json"
        return [
            # (host, action, argument, accepted)
            ("paper", "upgrade-paired", self.TODAY_PAIRED, True),
            ("paper", "upgrade-paired", longest, True),
            ("paper", "upgrade-paired", blob[:400], False),
            ("paper", "upgrade-paired", self.TODAY_PAIRED + "/extra", False),
            ("paper", "upgrade-paired-recover", recover, True),
            ("paper", "upgrade-paired-recover", sha + "/" + blob[:300] + ".json", False),
            ("paper", "research-export", "rd-20261105-09:" + blob[:584], False),
            ("research", "upload-runs", blob[:577], False),
            ("research", "upgrade-paired", self.TODAY_PAIRED, False),
            ("paper", "status", "", True),
            ("paper", "timeline", "a" * 200, True),
            ("paper", "timeline", "a" * 201, False),
            ("paper", "timeline", "2026-11-18;id", False),
            # Build transfers: the job signs the URLs, so the inputs are hashes only.
            ("research", "build-paper-upload", "c" * 40, True),
            ("research", "build-paper-upload", "c" * 40 + ":" + blob[:100], False),
            ("paper", "build-paper-upload", "c" * 40, False),
            ("paper", "import-release-from-build", self.IMPORT_FROM_BUILD, True),
            ("paper", "import-release-from-build", self.IMPORT_FROM_BUILD + "/x", False),
            ("paper", "import-release-from-build", "c" * 40 + ":" + blob[:200], False),
            ("research", "import-release-from-build", self.IMPORT_FROM_BUILD, False),
        ]

    IMPORT_FROM_BUILD = "c" * 40 + "/sha256:" + "d" * 64 + "/" + "e" * 64 + "/" + "f" * 64

    def _host_command_check_step(self):
        text = (REPO / ".github" / "workflows" / "host-command.yml").read_text(encoding="utf-8")
        block = text.split("- name: Check inputs", 1)[1].split("      - name:", 1)[0]
        lines = block.split("run: |\n", 1)[1].splitlines()
        return "\n".join(line[10:] for line in lines) + "\n"

    def test_host_command_argument_shapes_without_bash(self):
        step = self._host_command_check_step()
        paired = re.search(r"^paired='([^']+)'$", step, re.M).group(1)
        paired_recover = re.search(r"^paired_recover='([^']+)'$", step, re.M).group(1)
        upload = re.search(r"^upload='([^']+)'$", step, re.M).group(1)
        import_build = re.search(r"^import_build='([^']+)'$", step, re.M).group(1)
        self.assertIn('if [[ "$HOST" == paper && "$ACTION" == upgrade-paired ]]; then', step)
        self.assertIn('elif [[ "$HOST" == paper && "$ACTION" == upgrade-paired-recover ]]; then', step)
        self.assertEqual(step.count("{0,200}"), 2, "every other argument keeps the 200 bound")
        self.assertNotRegex(step, r"\{0,(?!200\}|40\}|127\}|149\})\d+\}", "no other repetition bound")
        generic = re.compile(r"^[A-Za-z0-9_.:/=-]{0,200}$")
        for host, action, argument, accepted in self._host_command_input_cases():
            if action == "build-paper-upload":
                matched = host == "research" and re.fullmatch(upload.strip("^$"), argument) is not None
            elif action == "import-release-from-build":
                matched = host == "paper" and re.fullmatch(import_build.strip("^$"), argument) is not None
            elif host == "paper" and action == "upgrade-paired":
                matched = re.fullmatch(paired.strip("^$"), argument) is not None
            elif host == "paper" and action == "upgrade-paired-recover":
                matched = re.fullmatch(paired_recover.strip("^$"), argument) is not None
            else:
                matched = generic.fullmatch(argument) is not None
            self.assertEqual(matched, accepted, (host, action, len(argument)))

    def test_host_command_check_step_runs_in_bash(self):
        bash = shutil.which("bash")
        if bash is None:
            self.skipTest("bash is not installed")
        step = self._host_command_check_step()
        with tempfile.TemporaryDirectory() as directory:
            for host, action, argument, accepted in self._host_command_input_cases():
                env = {"PATH": os.environ.get("PATH", ""), "HOST": host, "ACTION": action, "ARGUMENT": argument,
                       "WAIT_MINUTES": "5", "GITHUB_ENV": str(Path(directory) / "github_env")}
                result = subprocess.run([bash, "-c", step], env=env, capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode == 0, accepted, (host, action, len(argument), result.stdout))

    def _host_command_signer(self):
        text = (REPO / ".github" / "workflows" / "host-command.yml").read_text(encoding="utf-8")
        block = text.split("- name: Sign the build transfer", 1)[1].split("      - name:", 1)[0]
        source = block.split("<<'PY'\n", 1)[1].split("\n          PY\n", 1)[0]
        source = "\n".join(line[10:] for line in source.splitlines())
        source = source.split("\ndocument_action, document_argument = main(os.environ)", 1)[0]
        namespace = {}
        exec(compile(source, "host-command-signer", "exec"), namespace)
        return namespace

    def test_host_command_build_transfer_matches_what_the_hosts_accept(self):
        signer = self._host_command_signer()
        env = {"AWS_ACCESS_KEY_ID": "ASIAEXAMPLEKEY", "AWS_SECRET_ACCESS_KEY": "example/secret+key",
               "AWS_SESSION_TOKEN": "token/with+chars=="}
        commit = "c" * 40
        host = "ai-quant-lab-artifactbucket-rmywyeyqr838.s3.ap-east-2.amazonaws.com"
        for action, argument, document_action, keys in (
            ("build-paper-upload", commit, "build-paper", {"schema_version", "image_url", "bundle_url"}),
            ("import-release-from-build", self.IMPORT_FROM_BUILD, "import-release",
             {"schema_version", "image_url", "bundle_url", "image_id", "image_sha256", "bundle_sha256"}),
        ):
            with self.subTest(action=action):
                got_action, got_argument = signer["main"](dict(env, ACTION=action, ARGUMENT=argument))
                self.assertEqual(got_action, document_action)
                prefix, encoded = got_argument.split(":", 1)
                self.assertEqual(prefix, commit)
                # The documents accept only [A-Za-z0-9_.:/=-] and base64url without padding.
                self.assertRegex(encoded, r"^[A-Za-z0-9_-]+$")
                request = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
                self.assertEqual(set(request), keys)
                self.assertEqual(request["schema_version"], 1)
                for key, name in (("image_url", "runtime-image.tar.gz"), ("bundle_url", "host-control.tar.gz")):
                    url = urllib.parse.urlsplit(request[key])
                    self.assertEqual((url.scheme, url.netloc, url.path, url.fragment),
                                     ("https", host, "/transfers/paper/builds/cccccccccccc/" + name, ""))
                    self.assertTrue(urllib.parse.parse_qs(url.query).get("X-Amz-Signature"))
                if action == "import-release-from-build":
                    self.assertEqual(request["image_id"], "sha256:" + "d" * 64)
                    self.assertEqual((request["image_sha256"], request["bundle_sha256"]), ("e" * 64, "f" * 64))

    def test_host_command_signature_known_answer(self):
        # Runs without botocore (the runner has none): the signatures botocore 1.35.99 gives for
        # these inputs, checked by test_host_command_signature_is_sigv4 where botocore is installed.
        import datetime
        signer = self._host_command_signer()
        now = datetime.datetime(2026, 11, 20, 3, 30, 0, tzinfo=datetime.timezone.utc)
        key = "transfers/paper/builds/cccccccccccc/runtime-image.tar.gz"
        for method, signature in (("PUT", "811277e1b17b80adb4c4fecc8a40a621a53ee96d24e2a093beb6b915cf1c8412"),
                                  ("GET", "7e51e6bc2ccbd56807f19835a74d8dfe04b871a2474d0df8c04c6279b425c3d4")):
            url = signer["presign"](method, key, now, "ASIAEXAMPLEKEY", "example/secret+key", "token/with+chars==")
            self.assertEqual(urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["X-Amz-Signature"], [signature], method)

    def test_host_command_masks_the_signed_request_before_anything_can_print_it(self):
        text = (REPO / ".github" / "workflows" / "host-command.yml").read_text(encoding="utf-8")
        block = text.split("- name: Sign the build transfer", 1)[1].split("      - name:", 1)[0]
        shell = block.split("\n          PY\n", 1)[1]
        lines = [line.strip() for line in shell.splitlines() if line.strip()]
        mask = lines.index('echo "::add-mask::$document_argument"')
        writes = [i for i, line in enumerate(lines) if "$GITHUB_ENV" in line]
        self.assertTrue(writes and mask < min(writes), "mask before the value reaches GITHUB_ENV")
        # Nothing in the step prints the request or the signed argument except the mask itself.
        for line in lines:
            if line.startswith("echo") and line != lines[mask] and "$GITHUB_ENV" not in line:
                self.assertNotIn("$request\"", line)
                self.assertNotIn("$document_argument", line)
                self.assertNotIn("${request}", line)
        summary = text.split("- name: Send the command", 1)[1]
        self.assertNotIn("DOCUMENT_ARGUMENT", summary.split("parameters=", 1)[1].split("command_id=", 1)[1])

    def test_host_command_signature_is_sigv4(self):
        # Checked against botocore when it is installed (it is not on the runner the workflow uses,
        # which is why the workflow signs with the standard library).
        try:
            from botocore.auth import S3SigV4QueryAuth
            from botocore.awsrequest import AWSRequest
            from botocore.credentials import Credentials
        except ImportError:
            self.skipTest("botocore is not installed")
        import datetime
        from unittest import mock
        signer = self._host_command_signer()
        now = datetime.datetime(2026, 11, 20, 3, 30, 0, tzinfo=datetime.timezone.utc)
        host = "ai-quant-lab-artifactbucket-rmywyeyqr838.s3.ap-east-2.amazonaws.com"
        key = "transfers/paper/builds/cccccccccccc/runtime-image.tar.gz"
        for method in ("PUT", "GET"):
            with self.subTest(method=method):
                ours = signer["presign"](method, key, now, "ASIAEXAMPLEKEY", "example/secret+key", "token/with+chars==")
                request = AWSRequest(method=method, url="https://" + host + "/" + key)
                auth = S3SigV4QueryAuth(Credentials("ASIAEXAMPLEKEY", "example/secret+key", "token/with+chars=="),
                                        "s3", "ap-east-2", expires=3000)
                # botocore 1.36+ reads the clock through botocore.auth.get_current_datetime;
                # older releases call datetime.datetime directly. Pin both.
                with mock.patch("botocore.auth.datetime") as clock, \
                        mock.patch("botocore.auth.get_current_datetime", create=True,
                                   return_value=now.replace(tzinfo=None)):
                    clock.datetime.now.return_value = now.replace(tzinfo=None)
                    clock.datetime.utcnow.return_value = now.replace(tzinfo=None)
                    auth.add_auth(request)
                theirs = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(request.url).query))
                mine = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(ours).query))
                self.assertEqual(mine, theirs)

    def test_host_command_holds_the_role_in_the_step_that_assumes_it(self):
        # First real run, 2026-11-13: the role was assumed, then the same step's identity check ran
        # without credentials (NoCredentials), because $GITHUB_ENV only reaches the later steps.
        text = (REPO / ".github" / "workflows" / "host-command.yml").read_text(encoding="utf-8")
        assume = text.split("- name: Assume the host-command role", 1)[1].split("      - name:", 1)[0]
        # Both lines have to be whole, uncommented lines inside the loop: an export after `done` would
        # only carry the last value, and the identity check would fail the same way.
        loop, after_loop = assume.split("for pair in ", 1)[1].split("\n          done\n", 1)
        lines = [line.strip() for line in loop.splitlines()]
        self.assertIn('echo "${pair##*:}=$value" >> "$GITHUB_ENV"', lines)
        self.assertIn('export "${pair##*:}=$value"', lines,
                      "the assume step must export the role's credentials into its own shell")
        self.assertIn("aws sts get-caller-identity", after_loop)

    def test_r3_cov_3_pass_workflows_are_read_only(self):
        directory = REPO / ".github" / "workflows"
        passing = sorted(name for name, cls in self.guard.WORKFLOWS.items() if cls == "PASS")
        self.assertTrue(passing)
        for name in passing:
            with self.subTest(workflow=name):
                problems = pass_workflow_problems((directory / name).read_text(encoding="utf-8"), self.guard.WORKFLOWS)
                self.assertEqual(problems, [], "%s is classified PASS but %s; classify it ASK in guard.py" % (name, problems))

    def test_r3_cov_3_pass_check_catches_a_deploying_job(self):
        base = (REPO / ".github" / "workflows" / "dashboard-check.yml").read_text(encoding="utf-8")
        mutations = (
            "  promote:\n    uses: ./.github/workflows/cloud-deploy.yml\n    secrets: inherit\n",
            "  promote:\n    uses: ./.github/workflows/cloud-deploy.yml\n",
            "  promote:\n    uses: other/repo/.github/workflows/x.yml@main\n",
            "  promote:\n    runs-on: ubuntu-latest\n    environment: paper-release\n    steps:\n      - run: echo x\n",
            "  promote:\n    runs-on: ubuntu-latest\n    permissions:\n      id-token: write\n    steps:\n      - run: echo x\n",
            "  promote:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ${{ secrets.AWS_ROLE }}\n",
            "  promote:\n    runs-on: ubuntu-latest\n    permissions:\n      contents: write\n    steps:\n      - run: echo x\n",
        )
        self.assertEqual(pass_workflow_problems(base, self.guard.WORKFLOWS), [])
        for mutation in mutations:
            with self.subTest(mutation=mutation.splitlines()[1]):
                self.assertTrue(pass_workflow_problems(base.rstrip("\n") + "\n" + mutation, self.guard.WORKFLOWS))
        self.assertEqual(pass_workflow_problems(
            base.rstrip("\n") + "\n  again:\n    uses: ./.github/workflows/paper-switch-check.yml\n", self.guard.WORKFLOWS), [])

    def test_class_values(self):
        for table in (self.guard.BROKER_SUBCOMMANDS, self.guard.RISK_SUBCOMMANDS, self.guard.CLOUD_OPERATIONS_ACTIONS):
            for name, cls in table.items():
                self.assertIn(cls, VALID_CLASSES, name)
        for name, cls in self.guard.WORKFLOWS.items():
            self.assertIn(cls, VALID_CLASSES | {"CLOUD_OPS"}, name)
        self.assertNotIn("G0", self.guard.RISK_SUBCOMMANDS.values())

    def test_required_classifications(self):
        broker = self.guard.BROKER_SUBCOMMANDS
        self.assertEqual(broker["execution-submit"], "DENY")
        self.assertEqual(broker["simulation-test-futures-order"], "DENY")
        self.assertEqual(broker["simulation-night-probe"], "DENY")
        self.assertEqual(broker["simulation-recovery-order"], "G0")
        self.assertEqual(broker["simulation-instrument"], "PASS")
        self.assertEqual(broker["paper-aggregate-snapshots"], "G0")
        for name in ("kill-switch", "execution-cancel", "paper-close-eod", "paper-close-session", "paper-risk-exit",
                     "reconcile", "execution-reconcile", "execution-status", "snapshot", "paper-snapshot"):
            self.assertEqual(broker[name], "G0", name)
        self.assertEqual(self.guard.RISK_SUBCOMMANDS["authorize-execution"], "DENY")
        actions = self.guard.CLOUD_OPERATIONS_ACTIONS
        for name in ("run-tool", "run-host-tool", "upload-artifact", "agent-paper-replay-entry"):
            self.assertEqual(actions[name], "DENY", name)
        for name in ("status", "logs", "agent-paper-status", "agent-paper-timeline", "agent-paper-recovery-status",
                     "agent-paper-safe-close", "agent-paper-deactivate", "agent-paper-trial-deactivate",
                     "agent-paper-recovery-order"):
            self.assertEqual(actions[name], "G0", name)
        workflows = self.guard.WORKFLOWS
        self.assertEqual(workflows["live-runtime-promotion.yml"], "DENY")
        self.assertEqual(workflows["cloud-runtime.yml"], "ASK")
        self.assertEqual(workflows["cloud-operations.yml"], "CLOUD_OPS")
        for name in ("dashboard-check.yml", "paper-switch-check.yml", "repo-guard.yml"):
            self.assertEqual(workflows[name], "PASS", name)
        for name in ("cloud-deploy.yml", "paper-release.yml", "dashboard-release.yml", "paper-validation.yml",
                     "runtime-security-probe.yml", "infrastructure-change-set.yml"):
            self.assertEqual(workflows[name], "ASK", name)

    def test_g0_repository_matches_the_harness_text(self):
        # The G0 dispatch fast path accepts `--repo` only for the repository the skills and agents dispatch to.
        repos = set()
        for directory in (REPO / ".claude" / "skills", REPO / ".claude" / "agents", REPO / ".claude" / "rules"):
            for path in directory.rglob("*.md"):
                repos.update(re.findall(r"(?:--repo|-R) +([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", path.read_text(encoding="utf-8")))
        # Since the AWS control workflow was retired no harness text dispatches
        # one; any that does names only the guard's repository.
        self.assertLessEqual(repos, {self.guard.G0_REPOSITORY})

    def test_kill_switch_cannot_deactivate(self):
        source = (REPO / "tools" / "broker" / "bin" / "broker.py").read_text(encoding="utf-8")
        match = re.search(r'kill_switch\.add_argument\(\s*"--action",.*?choices=\(([^)]*)\)', source, re.S)
        self.assertIsNotNone(match, "kill-switch --action choices not found")
        choices = {c.strip().strip("'\"") for c in match.group(1).split(",") if c.strip()}
        self.assertEqual(choices, {"status", "activate"}, "kill-switch is G0 only while it cannot deactivate")


if __name__ == "__main__":
    unittest.main()
