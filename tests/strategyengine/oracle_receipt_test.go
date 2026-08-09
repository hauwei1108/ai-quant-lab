package strategyengine_test

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

type directionalCarryOracleReceipt struct {
	Status       string `json:"status"`
	CaseCount    int    `json:"case_count"`
	EngineID     string `json:"engine_id"`
	FunctionName string `json:"function_name"`
	OracleSource struct {
		Path   string `json:"path"`
		SHA256 string `json:"sha256"`
	} `json:"oracle_source"`
	Fixture struct {
		Path   string `json:"path"`
		SHA256 string `json:"sha256"`
	} `json:"fixture"`
	Reproduction struct {
		ExactCommandAvailable bool   `json:"exact_command_available"`
		Command               string `json:"command"`
		CommandSHA256         string `json:"command_sha256"`
		ReplayScript          struct {
			Path   string `json:"path"`
			SHA256 string `json:"sha256"`
		} `json:"replay_script"`
	} `json:"reproduction"`
	Authority struct {
		Investment bool `json:"investment_authority"`
		Risk       bool `json:"risk_authority"`
		Broker     bool `json:"broker_authority"`
		Paper      bool `json:"paper_authority"`
		Live       bool `json:"live_authority"`
		Automation bool `json:"automation_authority"`
	} `json:"authority"`
	OperationalEffect string `json:"operational_effect"`
}

func TestDirectionalCarryOracleReceiptBindsCurrentArtifacts(t *testing.T) {
	root := filepath.Join("..", "..")
	receiptPath := filepath.Join(root, "reports", "architecture", "2026-08-09-go-strategy-engine-directional-carry-oracle-receipt.json")
	content, err := os.ReadFile(receiptPath)
	if err != nil {
		t.Fatal(err)
	}
	var receipt directionalCarryOracleReceipt
	if err := json.Unmarshal(content, &receipt); err != nil {
		t.Fatal(err)
	}
	if receipt.Status != "pass" || receipt.CaseCount != 12 || receipt.EngineID != "tx-directional-carry" || receipt.FunctionName != "evaluate_directional_carry_signal" {
		t.Fatalf("receipt contract = %#v", receipt)
	}
	if receipt.OperationalEffect != "none" || receipt.Authority.Investment || receipt.Authority.Risk || receipt.Authority.Broker || receipt.Authority.Paper || receipt.Authority.Live || receipt.Authority.Automation {
		t.Fatalf("receipt authority/effect = %#v/%q", receipt.Authority, receipt.OperationalEffect)
	}
	const exactCommand = "python tests/strategyengine/directional_carry_oracle.py"
	if !receipt.Reproduction.ExactCommandAvailable || receipt.Reproduction.Command != exactCommand {
		t.Fatalf("replay command contract = %#v", receipt.Reproduction)
	}
	assertReceiptSHA256(t, []byte(receipt.Reproduction.Command), receipt.Reproduction.CommandSHA256, "replay command")
	assertReceiptFileSHA256(t, root, receipt.Reproduction.ReplayScript.Path, receipt.Reproduction.ReplayScript.SHA256)
	assertReceiptFileSHA256(t, root, receipt.OracleSource.Path, receipt.OracleSource.SHA256)
	assertReceiptFileSHA256(t, root, receipt.Fixture.Path, receipt.Fixture.SHA256)

	command := exec.Command("python", "tests/strategyengine/directional_carry_oracle.py")
	command.Dir = root
	output, err := command.CombinedOutput()
	if err != nil {
		t.Fatalf("oracle replay failed: %v: %s", err, output)
	}
	var replay struct {
		Status    string `json:"status"`
		CaseCount int    `json:"case_count"`
	}
	if err := json.Unmarshal([]byte(strings.TrimSpace(string(output))), &replay); err != nil {
		t.Fatalf("oracle replay output = %q: %v", output, err)
	}
	if replay.Status != "pass" || replay.CaseCount != 12 {
		t.Fatalf("oracle replay result = %#v", replay)
	}
}

func assertReceiptFileSHA256(t *testing.T, root, relativePath, want string) {
	t.Helper()
	content, err := os.ReadFile(filepath.Join(root, filepath.FromSlash(relativePath)))
	if err != nil {
		t.Fatal(err)
	}
	sum := sha256.Sum256(content)
	if got := hex.EncodeToString(sum[:]); got != want {
		t.Fatalf("sha256 %s = %s, want %s", relativePath, got, want)
	}
}

func assertReceiptSHA256(t *testing.T, content []byte, want, label string) {
	t.Helper()
	sum := sha256.Sum256(content)
	if got := hex.EncodeToString(sum[:]); got != want {
		t.Fatalf("sha256 %s = %s, want %s", label, got, want)
	}
}
