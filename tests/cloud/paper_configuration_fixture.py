"""Synthetic immutable configuration assets, without Host orchestration imports."""
import base64
from pathlib import Path

from tools.ops.lib import paper_configuration as configuration
from tools.ops.lib.paper_trial_candidate import encoded

ROOT = Path(__file__).resolve().parents[2]
IMAGE = "111111111111.dkr.ecr.ap-east-2.amazonaws.com/runtime@sha256:" + "a" * 64

def configuration_request():
    def ref(path, raw):
        return {"path": path, "sha256": configuration.checksum(raw)}
    signal_path = "workspace/research/cycles/fixture/signal.yaml"
    contract_path = "workspace/research/cycles/fixture/contract.yaml"
    signal, contract = b"protective_stop_points: 380\n", b"status: frozen\n"
    assessment = {"strategy_id": "sector", "version": "0.1.1", "paper_signal_config_reference": ref(signal_path, signal), "data_contract_reference": ref(contract_path, contract)}
    admission = encoded({"assessment": assessment})
    contents = {"strategies/library/sector/0.1.1.yaml": b"strategy_id: sector\nversion: 0.1.1\n", "strategies/state/sector/0.1.1.json": encoded({"strategy_id": "sector", "version": "0.1.1"}), "workspace/validation/provisional-paper/sector-0.1.1.json": admission, signal_path: signal, contract_path: contract}
    return {"runtime_context": {"eligible_strategy_id": "sector", "eligible_strategy_version": "0.1.1", "qualification_reference": ref("workspace/validation/provisional-paper/sector-0.1.1.json", admission), "paper_signal_config_reference": ref(signal_path, signal)}, "strategy_assets": [{**ref(path, raw), "content_base64": base64.b64encode(raw).decode()} for path, raw in contents.items()]}
