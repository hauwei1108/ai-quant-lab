from __future__ import annotations

import importlib.util
import pathlib
import tempfile
import unittest
from unittest import mock


ROOT = pathlib.Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "deploy/host-broker/gateway.py"
SPEC = importlib.util.spec_from_file_location("host_broker_gateway", MODULE_PATH)
assert SPEC and SPEC.loader
gateway_module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gateway_module)


class HostBrokerGatewayTest(unittest.TestCase):
    def test_observation_context_only_reads_its_own_order_checked_snapshot(self):
        nonce = "a" * 24
        context = f"/opt/aiql/workspace/automation/agent-paper-observation-{nonce}.json"
        output = f"/opt/aiql/workspace/risk/snapshots/agent-paper-20260924-observation-{nonce}-simulation-20260924T081651.json"
        arguments = ["simulation-snapshot", "--context", context, "--output", output, "--check-orders", "--format", "json"]
        result = self.gateway.execute({"schema_version": 1, "tool": "broker", "arguments": arguments})
        self.assertEqual(result["exit_code"], 0, result)
        denied = [
            [arg for arg in arguments if arg != "--check-orders"],
            arguments + ["--context", context],
            arguments + ["--confirm-simulation"],
            [arg.replace(nonce, "b" * 24) if arg == output else arg for arg in arguments],
            [arg.replace("agent-paper-observation-", "../automation/agent-paper-observation-") if arg == context else arg for arg in arguments],
        ]
        for command in gateway_module.AGENT_PAPER_COMMANDS - {"simulation-snapshot"}:
            denied.append([command, "--context", context, "--client-order-id", "agent-paper-20260924-day-entry-1", "--confirm-simulation", "--format", "json"])
        for request in denied:
            with self.subTest(arguments=request):
                result = self.gateway.execute({"schema_version": 1, "tool": "broker", "arguments": request})
                self.assertEqual(result["exit_code"], 2, result)
        self.assertEqual(len(self.calls), 1)

    def test_profit_loss_query_accepts_only_read_only_date_options(self):
        arguments=["simulation-profit-loss","--context","/opt/aiql/workspace/automation/agent-paper-safety-aaaaaaaaaaaaaaaaaaaaaaaa.json","--trading-date","2026-09-09","--format","json"]
        response=self.gateway.execute({"schema_version":1,"tool":"broker","arguments":arguments})
        self.assertEqual(response["exit_code"],0,response)
        for extra in (["--confirm-simulation"],["--authorization","/opt/aiql/workspace/execution/authorizations/agent-paper-20260909-entry.json"]):
            response=self.gateway.execute({"schema_version":1,"tool":"broker","arguments":arguments+extra})
            self.assertEqual(response["exit_code"],2,response)

    def test_recovery_snapshot_order_check_remains_a_read_only_bounded_command(self):
        arguments = ["simulation-snapshot", "--context", "/opt/aiql/workspace/automation/agent-paper-broker-context.json", "--output", "/opt/aiql/workspace/risk/snapshots/agent-paper-20260908-simulation-20260908T001000.json", "--check-orders", "--format", "json"]
        response = self.gateway.execute({"schema_version": 1, "tool": "broker", "arguments": arguments})
        self.assertEqual(response["exit_code"], 0, response)
        self.assertIn("--check-orders", self.calls[0][1])

    def test_safety_execution_evidence_uses_bounded_context_without_login_flags(self) -> None:
        arguments = ["execution-evidence", "--context", "/opt/aiql/workspace/automation/agent-paper-safety-aaaaaaaaaaaaaaaaaaaaaaaa.json", "--cycle-id", "agent-paper-20260907", "--format", "json"]
        response = self.gateway.execute({"schema_version": 1, "tool": "broker", "arguments": arguments})
        self.assertEqual(response["exit_code"], 0, response)
        self.assertEqual(pathlib.Path(self.calls[0][1][2]), self.paper / "workspace/automation/agent-paper-safety-aaaaaaaaaaaaaaaaaaaaaaaa.json")

    def test_safety_context_allows_close_and_recovery_close_but_never_open(self) -> None:
        context = "/opt/aiql/workspace/automation/agent-paper-safety-aaaaaaaaaaaaaaaaaaaaaaaa.json"
        for suffix, expected in (("exit", 0), ("recovery-exit", 0), ("day-exit-3", 0), ("recovery-exit-3", 0), ("multi-day-exit-2", 0), ("multi-day-exit", 2), ("entry", 2), ("day-entry-3", 2), ("multi-day-entry-2", 2)):
            client_order_id = f"agent-paper-20260907-{suffix}"
            response = self.gateway.execute({"schema_version":1, "tool":"broker", "arguments":["execution-submit", "--context", context, "--authorization", f"/opt/aiql/workspace/execution/authorizations/{client_order_id}.json", "--client-order-id", client_order_id, "--confirm-simulation", "--format", "json"]})
            self.assertEqual(response["exit_code"], expected, response)

    def test_rehearsal_context_can_snapshot_but_never_submit(self) -> None:
        context = "/opt/aiql/workspace/automation/agent-paper-rehearsal-aaaaaaaaaaaaaaaaaaaaaaaa.json"
        snapshot = self.gateway.execute({"schema_version":1,"tool":"broker","arguments":["simulation-snapshot","--context",context,"--output","/opt/aiql/workspace/risk/snapshots/agent-paper-20260923-simulation-20260923T084700.json","--check-orders","--format","json"]})
        self.assertEqual(snapshot["exit_code"], 0, snapshot)
        client_order_id = "agent-paper-20260923-day-entry-1"
        submit = self.gateway.execute({"schema_version":1,"tool":"broker","arguments":["execution-submit","--context",context,"--authorization",f"/opt/aiql/workspace/execution/authorizations/{client_order_id}.json","--client-order-id",client_order_id,"--confirm-simulation","--format","json"]})
        self.assertEqual(submit["exit_code"], 2, submit)
        self.assertEqual(len(self.calls), 1)

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.temporary.name)
        self.release = root / "release"
        self.paper = root / "paper"
        (self.release / "workspace/contexts").mkdir(parents=True)
        (self.paper / "workspace/data").mkdir(parents=True)
        (self.paper / "workspace/broker").mkdir(parents=True)
        (self.paper / "runtime").mkdir(parents=True)
        self.gate = root / "control" / "RECOVERY_REQUIRES_RECONCILIATION"
        self.gate.parent.mkdir()
        self.calls: list[tuple[str, list[str]]] = []
        self.gateway = gateway_module.Gateway(
            self.release,
            self.paper,
            root / "secrets",
            runner=self._run,
            recovery_gate=self.gate,
        )

    def test_control_gate_blocks_new_entry_but_not_close_or_cancel(self):
        def request(command, suffix):
            client = "agent-paper-20261013-" + suffix
            args = [command, "--context", "/opt/aiql/workspace/automation/agent-paper-broker-context.json", "--client-order-id", client, "--confirm-simulation", "--format", "json"]
            if command == "execution-submit":
                args += ["--authorization", f"/opt/aiql/workspace/execution/authorizations/{client}.json"]
            return {"schema_version": 1, "tool": "broker", "arguments": args}
        authorization = self.paper / "workspace/execution/authorizations/agent-paper-20261013-exit.json"
        authorization.parent.mkdir(parents=True)
        authorization.write_text('{"order":{"position_effect":"Close"}}', encoding="utf-8")
        self.gate.write_text("safety in progress", encoding="utf-8")
        denied = self.gateway.execute(request("execution-submit", "entry"))
        self.assertEqual(denied["exit_code"], 2)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.gateway.execute(request("execution-submit", "exit"))["exit_code"], 0)
        self.assertEqual(self.gateway.execute(request("execution-cancel", "entry"))["exit_code"], 0)
        # Each day lot closes by its own slot id; the Gate never blocks it.
        for suffix in ("day-exit-3", "recovery-exit-3"):
            slot_close = self.paper / f"workspace/execution/authorizations/agent-paper-20261013-{suffix}.json"
            slot_close.write_text('{"order":{"position_effect":"Close"}}', encoding="utf-8")
            self.assertEqual(self.gateway.execute(request("execution-submit", suffix))["exit_code"], 0, suffix)
        self.assertEqual(self.gateway.execute(request("execution-submit", "day-entry-3"))["exit_code"], 2)
        for invalid in ('{"order":{"position_effect":"Open"}}', '{"order":{}}'):
            authorization.write_text(invalid, encoding="utf-8")
            before = len(self.calls)
            self.assertEqual(self.gateway.execute(request("execution-submit", "exit"))["exit_code"], 2)
            self.assertEqual(len(self.calls), before)
        self.gate.unlink()
        self.assertEqual(self.gateway.execute(request("execution-submit", "entry"))["exit_code"], 0)
        self.gate.mkdir()
        self.assertEqual(self.gateway.execute(request("execution-submit", "entry"))["exit_code"], 2)
        self.gate.rmdir()
        with mock.patch.object(self.gateway, "_recovery_gate") as gate:
            gate.parent = self.gate.parent
            gate.lstat.side_effect = PermissionError("PRIVATE_SENTINEL")
            unknown = self.gateway.execute(request("execution-submit", "entry"))
        self.assertNotEqual(unknown["exit_code"], 0)
        self.assertNotIn("PRIVATE_SENTINEL", str(unknown))

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _run(self, tool: str, arguments: list[str]) -> tuple[int, str, str]:
        self.calls.append((tool, arguments))
        return 0, '{"schema_version":1,"status":"ok"}\n', ""

    def test_accepts_registered_read_only_commands(self) -> None:
        response = self.gateway.execute(
            {
                "schema_version": 1,
                "tool": "broker",
                "arguments": [
                    "capabilities",
                    "--context",
                    "/opt/aiql/workspace/contexts/read-only.yaml",
                    "--format",
                    "json",
                ],
            }
        )
        self.assertEqual(response["exit_code"], 0)
        self.assertEqual(self.calls[0][0], "broker")
        self.assertEqual(
            pathlib.Path(self.calls[0][1][2]),
            self.release / "workspace/contexts/read-only.yaml",
        )

        for tool, command in (("broker", "execution-submit"), ("market", "news"), ("shell", "whoami")):
            denied = self.gateway.execute(
                {"schema_version": 1, "tool": tool, "arguments": [command]}
            )
            self.assertEqual(denied["exit_code"], 2)

    def test_allows_only_bounded_agent_paper_simulation_execution(self) -> None:
        client_order_id = "agent-paper-20260814-entry"
        accepted = self.gateway.execute(
            {
                "schema_version": 1,
                "tool": "broker",
                "arguments": [
                    "execution-submit",
                    "--context",
                    "/opt/aiql/workspace/automation/agent-paper-broker-context.json",
                    "--authorization",
                    f"/opt/aiql/workspace/execution/authorizations/{client_order_id}.json",
                    "--client-order-id",
                    client_order_id,
                    "--confirm-simulation",
                    "--format",
                    "json",
                ],
            }
        )
        self.assertEqual(accepted["exit_code"], 0)
        translated = self.calls[0][1]
        self.assertEqual(
            pathlib.Path(translated[translated.index("--authorization") + 1]),
            self.paper / f"workspace/execution/authorizations/{client_order_id}.json",
        )

        rejected_arguments = [
            [
                "execution-submit",
                "--context",
                "/opt/aiql/workspace/automation/agent-paper-broker-context.json",
                "--authorization",
                f"/opt/aiql/workspace/execution/authorizations/{client_order_id}.json",
                "--client-order-id",
                client_order_id,
                "--format",
                "json",
            ],
            [
                "execution-submit",
                "--context",
                "/opt/aiql/workspace/automation/agent-paper-broker-context.json",
                "--authorization",
                f"/opt/aiql/workspace/execution/authorizations/{client_order_id}.json",
                "--client-order-id",
                client_order_id,
                "--confirm-simulation",
                "--confirm-taiwan-ip",
                "--format",
                "json",
            ],
            [
                "execution-status",
                "--context",
                "/opt/aiql/workspace/automation/agent-paper-broker-context.json",
                "--client-order-id",
                "ordinary-paper-order",
                "--refresh",
                "--format",
                "json",
            ],
        ]
        for arguments in rejected_arguments:
            with self.subTest(arguments=arguments):
                denied = self.gateway.execute(
                    {"schema_version": 1, "tool": "broker", "arguments": arguments}
                )
                self.assertEqual(denied["exit_code"], 2)

        self.assertEqual(len(self.calls), 1)

    def test_candidate_validation_context_can_only_read_the_simulation_instrument(self) -> None:
        validation_context = "/opt/aiql/workspace/automation/agent-paper-candidate-validation-context.yaml"
        accepted = self.gateway.execute(
            {
                "schema_version": 1,
                "tool": "broker",
                "arguments": [
                    "simulation-instrument",
                    "--context",
                    validation_context,
                    "--contract",
                    "TMFR1",
                    "--format",
                    "json",
                ],
            }
        )
        self.assertEqual(accepted["exit_code"], 0)

        denied = self.gateway.execute(
            {
                "schema_version": 1,
                "tool": "broker",
                "arguments": [
                    "execution-submit",
                    "--context",
                    validation_context,
                    "--authorization",
                    "/opt/aiql/workspace/execution/authorizations/agent-paper-20260814-entry.json",
                    "--client-order-id",
                    "agent-paper-20260814-entry",
                    "--confirm-simulation",
                    "--format",
                    "json",
                ],
            }
        )
        self.assertEqual(denied["exit_code"], 2)
        self.assertEqual(len(self.calls), 1)

    def test_allows_agent_paper_cancel_only_with_simulation_confirmation(self) -> None:
        client_order_id = "agent-paper-20260814-entry"
        base = [
            "execution-cancel",
            "--context",
            "/opt/aiql/workspace/automation/agent-paper-broker-context.json",
            "--client-order-id",
            client_order_id,
            "--format",
            "json",
        ]
        denied = self.gateway.execute(
            {"schema_version": 1, "tool": "broker", "arguments": base}
        )
        self.assertEqual(denied["exit_code"], 2)
        accepted = self.gateway.execute(
            {
                "schema_version": 1,
                "tool": "broker",
                "arguments": base[:-2] + ["--confirm-simulation", "--format", "json"],
            }
        )
        self.assertEqual(accepted["exit_code"], 0)
        self.assertEqual(self.calls[0][1][0], "execution-cancel")

    def test_allows_only_isolated_simulation_replay_ids(self) -> None:
        replay_id = "agent-paper-replay-20260826-abcdef123456"
        client_order_id = replay_id + "-entry"
        accepted = self.gateway.execute(
            {
                "schema_version": 1,
                "tool": "broker",
                "arguments": [
                    "execution-submit",
                    "--context",
                    "/opt/aiql/workspace/automation/agent-paper-broker-context.json",
                    "--authorization",
                    f"/opt/aiql/workspace/execution/authorizations/{client_order_id}.json",
                    "--client-order-id",
                    client_order_id,
                    "--confirm-simulation",
                    "--format",
                    "json",
                ],
            }
        )
        self.assertEqual(accepted["exit_code"], 0)

        for invalid in (
            "agent-paper-live-20260826-entry",
            "agent-paper-replay-20260826-entry",
            "agent-paper-replay-20260826-abcdef123456-extra-entry",
        ):
            denied = self.gateway.execute(
                {
                    "schema_version": 1,
                    "tool": "broker",
                    "arguments": [
                        "execution-status",
                        "--context",
                        "/opt/aiql/workspace/automation/agent-paper-broker-context.json",
                        "--client-order-id",
                        invalid,
                        "--refresh",
                        "--format",
                        "json",
                    ],
                }
            )
            self.assertEqual(denied["exit_code"], 2)

    def test_recovery_cancel_allows_only_one_exact_replay_order(self) -> None:
        context = "/opt/aiql/workspace/automation/agent-paper-broker-context.json"
        client_order_id = "agent-paper-replay-20260826-0322015021bb45cd39-entry"
        accepted = self.gateway.execute(
            {
                "schema_version": 1,
                "tool": "broker",
                "arguments": [
                    "simulation-recovery-order",
                    "--context",
                    context,
                    "--client-order-id",
                    client_order_id,
                    "--confirm-simulation",
                    "--format",
                    "json",
                ],
            }
        )
        self.assertEqual(accepted["exit_code"], 0)
        self.assertEqual(self.calls[-1][1][0], "simulation-recovery-order")

        for invalid in (
            ["simulation-recovery-order", "--context", context, "--client-order-id", client_order_id, "--format", "json"],
            ["simulation-recovery-order", "--context", context, "--client-order-id", "agent-paper-20260826-entry", "--confirm-simulation", "--format", "json"],
        ):
            denied = self.gateway.execute({"schema_version": 1, "tool": "broker", "arguments": invalid})
            self.assertEqual(denied["exit_code"], 2)

    def test_night_probe_takes_only_its_own_context_its_own_id_and_the_gate(self) -> None:
        context = "/opt/aiql/workspace/automation/agent-paper-night-probe-" + "b" * 24 + ".json"
        probe = ["simulation-night-probe", "--context", context, "--client-order-id", "night-probe-202611022031", "--confirm-simulation", "--format", "json"]
        self.assertEqual(self.gateway.execute({"schema_version": 1, "tool": "broker", "arguments": probe})["exit_code"], 0)
        self.assertEqual(self.calls[-1][1][0], "simulation-night-probe")
        before = len(self.calls)
        for invalid in (
            [*probe[:5], "--format", "json"],
            [*probe[:4], "agent-paper-20261102-entry", *probe[5:]],
            [*probe[:2], "/opt/aiql/workspace/automation/agent-paper-safety-" + "a" * 24 + ".json", *probe[3:]],
            [*probe[:2], "/opt/aiql/workspace/automation/agent-paper-broker-context.json", *probe[3:]],
            [*probe, "--confirm-taiwan-ip"],
            [*probe, "--contract", "TXFR1"],
        ):
            denied = self.gateway.execute({"schema_version": 1, "tool": "broker", "arguments": invalid})
            self.assertEqual(denied["exit_code"], 2, invalid)
        self.gate.write_text("safety in progress", encoding="utf-8")
        self.assertEqual(self.gateway.execute({"schema_version": 1, "tool": "broker", "arguments": probe})["exit_code"], 2)
        self.assertEqual(len(self.calls), before)

    def test_snapshot_uses_the_active_daily_paper_cycle(self) -> None:
        context = "/opt/aiql/workspace/automation/agent-paper-broker-context.json"
        accepted = self.gateway.execute(
            {
                "schema_version": 1,
                "tool": "broker",
                "arguments": [
                    "simulation-snapshot",
                    "--context",
                    context,
                    "--output",
                    "/opt/aiql/workspace/risk/snapshots/agent-paper-20260825-simulation-20260825T085000.000000000.json",
                    "--format",
                    "json",
                ],
            }
        )
        self.assertEqual(accepted["exit_code"], 0)

        rejected = self.gateway.execute(
            {
                "schema_version": 1,
                "tool": "broker",
                "arguments": [
                    "simulation-snapshot",
                    "--context",
                    context,
                    "--output",
                    "/opt/aiql/workspace/risk/snapshots/agent-paper-status-20260825T085000-simulation-20260825T085000.000000000.json",
                    "--format",
                    "json",
                ],
            }
        )
        self.assertEqual(rejected["exit_code"], 2)
        self.assertEqual(len(self.calls), 1)

    def test_allows_read_only_completed_opening_observation(self) -> None:
        response = self.gateway.execute(
            {
                "schema_version": 1,
                "tool": "market",
                "arguments": [
                    "opening-observation",
                    "--context",
                    "/opt/aiql/workspace/contexts/read-only.yaml",
                    "--product",
                    "TMF",
                    "--contract",
                    "TMFR1",
                    "--date",
                    "2026-08-14",
                    "--output",
                    "/opt/aiql/workspace/data/market/realtime/opening.json",
                    "--format",
                    "json",
                ],
            }
        )
        self.assertEqual(response["exit_code"], 0)
        self.assertEqual(self.calls[0][0], "market")
        self.assertEqual(self.calls[0][1][0], "opening-observation")

    def test_allows_read_only_completed_opening_window(self) -> None:
        response = self.gateway.execute(
            {
                "schema_version": 1,
                "tool": "market",
                "arguments": [
                    "opening-window",
                    "--context",
                    "/opt/aiql/workspace/contexts/read-only.yaml",
                    "--product",
                    "TX",
                    "--contract",
                    "TXF202611",
                    "--date",
                    "2026-11-05",
                    "--through",
                    "09:00",
                    "--output",
                    "/opt/aiql/workspace/data/market/realtime/tx-opening-window-2026-11-05.json",
                    "--format",
                    "json",
                ],
            }
        )
        self.assertEqual(response["exit_code"], 0)
        self.assertEqual(self.calls[0][1][0], "opening-window")

    def test_maps_persistent_outputs_to_paper_ebs(self) -> None:
        response = self.gateway.execute(
            {
                "schema_version": 1,
                "tool": "market",
                "arguments": [
                    "contracts",
                    "--product",
                    "TX",
                    "--context=/opt/aiql/workspace/contexts/market.yaml",
                    "--output",
                    "/opt/aiql/workspace/data/market/contracts.json",
                ],
            }
        )
        self.assertEqual(response["exit_code"], 0)
        arguments = self.calls[0][1]
        self.assertIn(
            f"--context={self.release / 'workspace/contexts/market.yaml'}",
            arguments,
        )
        output = pathlib.Path(arguments[arguments.index("--output") + 1])
        self.assertEqual(output, self.paper / "workspace/data/market/contracts.json")

    def test_rejects_host_paths_text_output_and_unknown_fields(self) -> None:
        requests = [
            {
                "schema_version": 1,
                "tool": "broker",
                "arguments": ["capabilities", "--context", "/etc/passwd"],
            },
            {
                "schema_version": 1,
                "tool": "broker",
                "arguments": ["capabilities", "--format", "text"],
            },
            {
                "schema_version": 1,
                "tool": "broker",
                "arguments": ["capabilities"],
                "shell": True,
            },
        ]
        for request in requests:
            with self.subTest(request=request):
                response = self.gateway.execute(request)
                self.assertEqual(response["exit_code"], 2)
        self.assertEqual(self.calls, [])

    def test_run_tool_routes_shioaji_log_to_runtime_memory(self) -> None:
        python = self.release / "venv/bin/python"
        script = self.release / "tools/broker/bin/broker.py"
        python.parent.mkdir(parents=True)
        script.parent.mkdir(parents=True)
        python.touch()
        script.touch()
        self.gateway.secret_root.mkdir(parents=True)
        (self.gateway.secret_root / "SHIOAJI_API_KEY").write_text("test-key", encoding="utf-8")
        (self.gateway.secret_root / "SHIOAJI_SECRET_KEY").write_text(
            "test-secret", encoding="utf-8"
        )
        completed = mock.Mock(returncode=0, stdout="", stderr="")

        with mock.patch.object(gateway_module.subprocess, "run", return_value=completed) as run:
            self.gateway._run_tool("broker", ["health"])

        environment = run.call_args.kwargs["env"]
        self.assertEqual(environment["SJ_LOG_PATH"], "/run/aiql-broker/shioaji.log")
        self.assertEqual(
            environment["AIQL_MARKET_RUNTIME_ROOT"],
            str(self.paper),
        )
        self.assertNotIn("AIQL_MARKET_CONTEXT_ROOT", environment)


if __name__ == "__main__":
    unittest.main()
