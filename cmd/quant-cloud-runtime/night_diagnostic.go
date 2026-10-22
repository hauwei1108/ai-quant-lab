package main

import (
	"bytes"
	"context"
	"database/sql"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
)

const maxNightDiagnosticBytes = 8192

var nightDiagnosticID = regexp.MustCompile(`^agent-paper-stage-[a-f0-9]{32}$`)

var nightDiagnosticStages = map[string]bool{
	"night_reconcile": true, "night_instrument": true, "night_contracts": true,
	"night_session_evidence": true, "night_signal": true, "night_validation": true,
	"night_cash": true, "night_input_rehearsal": true, "night_review_observation": true,
}

var nightDiagnosticCodes = map[string]bool{
	"secret_unavailable": true, "sdk_unavailable": true, "market_data_service_error": true,
	"invalid_context": true, "invalid_input": true, "internal_error": true,
	"context_required": true, "max_attempts_invalid": true,
	"retry_interval_invalid": true, "session_evidence_output_not_allowed": true,
	"session_evidence_output_format_invalid": true, "session_evidence_output_exists": true,
	"session_bar_value_invalid": true, "product_contracts_not_found": true,
	"day_session_not_closed": true, "day_session_incomplete": true,
	"day_session_timestamp_mapping_invalid": true, "day_session_evidence_unavailable": true,
	"session_kbars_invalid": true, "session_evidence_date_not_current": true,
	"session_evidence_rehearsal_date_invalid": true, "contract_not_found": true,
	"contracts_unavailable": true, "contract_pair_invalid": true,
	"contract_pair_not_adjacent": true, "front_contract_volume_mismatch": true,
	"operational_session_evidence_missing": true, "operational_session_evidence_invalid": true,
	"operational_session_evidence_incomplete":         true,
	"operational_session_evidence_hash_mismatch":      true,
	"operational_session_evidence_aggregate_mismatch": true,
	"market_data_missing":                             true, "signal_date_outside_config": true,
	"signal_data_unavailable": true, "signal_date_unavailable": true,
	"host_tool_response_missing": true, "host_tool_response_invalid": true,
}

var nightResponseKinds = map[string]bool{
	"structured_error": true, "missing_envelope": true, "invalid_envelope": true,
	"oversized_envelope": true, "unrecognized_error_code": true,
	"not_applicable": true, "structured_success": true,
}

var nightCoverageModes = map[string]bool{
	"unix_epoch": true, "taipei_wall_clock_epoch_repaired": true, "iso_or_datetime": true,
	"unix_epoch_bar_end": true, "taipei_wall_clock_epoch_repaired_bar_end": true,
	"iso_or_datetime_bar_end": true,
}

var nightFailureStages = map[string]bool{
	"contract_lookup": true, "contract_metadata": true, "kbars_request": true,
	"kbars_validation": true, "session_deadline": true,
}

var nightExceptionTypes = map[string]bool{
	"TimeoutError": true, "ConnectionError": true, "ShioajiConnectionError": true, "ConnectionResetError": true,
	"ConnectionAbortedError": true, "BrokenPipeError": true, "OSError": true,
	"TypeError": true, "ValueError": true, "KeyError": true, "IndexError": true,
	"AttributeError": true, "RuntimeError": true, "OverflowError": true, "OtherError": true,
}

type nightCoverage struct {
	BarCount        int  `json:"bar_count"`
	MissingCount    int  `json:"missing_count"`
	UnexpectedCount int  `json:"unexpected_count"`
	Duplicate       bool `json:"duplicate"`
	BeforeWindow    bool `json:"before_window"`
	AfterWindow     bool `json:"after_window"`
	MissingIndex    *int `json:"missing_index,omitempty"`
}

type nightDiagnostic struct {
	SchemaVersion int    `json:"wrapper_log_schema_version"`
	EventType     string `json:"event_type"`
	BatchID       string `json:"batch_id"`
	Component     string `json:"component"`
	Stage         string `json:"stage"`
	Status        string `json:"status"`
	TradingDate   string `json:"trading_date"`
	OccurredAt    string `json:"occurred_at"`
	ErrorCode     string `json:"error_code"`
	Details       struct {
		ResponseKind      string                   `json:"response_kind"`
		ToolExitCode      *int                     `json:"tool_exit_code,omitempty"`
		FailureStage      string                   `json:"failure_stage,omitempty"`
		ExceptionType     string                   `json:"exception_type,omitempty"`
		CandidateCoverage map[string]nightCoverage `json:"candidate_coverage,omitempty"`
	} `json:"details"`
}

func recordNightDiagnostic(ctx context.Context, input io.Reader, path string) (map[string]any, error) {
	if input == nil || filepath.Base(path) != "operation-log.sqlite3" {
		return nil, fmt.Errorf("diagnostic input or store is unavailable")
	}
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() {
		return nil, fmt.Errorf("canonical operation log is unavailable")
	}
	probe, err := sql.Open("sqlite", path)
	if err != nil {
		return nil, fmt.Errorf("canonical operation log is unavailable")
	}
	var table string
	err = probe.QueryRowContext(ctx, "SELECT name FROM sqlite_master WHERE type='table' AND name='operation_log_events'").Scan(&table)
	_ = probe.Close()
	if err != nil || table != "operation_log_events" {
		return nil, fmt.Errorf("canonical operation log schema is unavailable")
	}
	raw, err := io.ReadAll(io.LimitReader(input, maxNightDiagnosticBytes+1))
	if err != nil || len(raw) == 0 || len(raw) > maxNightDiagnosticBytes {
		return nil, fmt.Errorf("diagnostic envelope size is invalid")
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	var diagnostic nightDiagnostic
	if err = decoder.Decode(&diagnostic); err != nil {
		return nil, fmt.Errorf("diagnostic envelope is invalid")
	}
	var extra any
	if decoder.Decode(&extra) != io.EOF {
		return nil, fmt.Errorf("diagnostic envelope has trailing data")
	}
	if diagnostic.SchemaVersion != 1 || diagnostic.EventType != "agent_paper_stage_result" ||
		!nightDiagnosticID.MatchString(diagnostic.BatchID) || diagnostic.Component != "portfolio-tick" ||
		!nightDiagnosticStages[diagnostic.Stage] || diagnostic.Status != "failed" ||
		!nightDiagnosticCodes[diagnostic.ErrorCode] && diagnostic.ErrorCode != diagnostic.Stage+"_failed" ||
		!nightResponseKinds[diagnostic.Details.ResponseKind] {
		return nil, fmt.Errorf("diagnostic contract is invalid")
	}
	date, err := time.Parse(time.DateOnly, diagnostic.TradingDate)
	if err != nil || date.Format(time.DateOnly) != diagnostic.TradingDate {
		return nil, fmt.Errorf("diagnostic trading date is invalid")
	}
	occurred, err := time.Parse(time.RFC3339, diagnostic.OccurredAt)
	if err != nil {
		return nil, fmt.Errorf("diagnostic timestamp is invalid")
	}
	if diagnostic.Details.ToolExitCode != nil && (*diagnostic.Details.ToolExitCode < 0 || *diagnostic.Details.ToolExitCode > 255) {
		return nil, fmt.Errorf("diagnostic tool exit code is invalid")
	}
	details := map[string]any{"response_kind": diagnostic.Details.ResponseKind}
	if diagnostic.Details.FailureStage != "" || diagnostic.Details.ExceptionType != "" {
		if !nightFailureStages[diagnostic.Details.FailureStage] || !nightExceptionTypes[diagnostic.Details.ExceptionType] {
			return nil, fmt.Errorf("diagnostic exception classification is invalid")
		}
		details["failure_stage"] = diagnostic.Details.FailureStage
		details["exception_type"] = diagnostic.Details.ExceptionType
	}
	if diagnostic.Details.ToolExitCode != nil {
		details["tool_exit_code"] = *diagnostic.Details.ToolExitCode
	}
	if len(diagnostic.Details.CandidateCoverage) > 0 {
		coverage := make(map[string]any, len(diagnostic.Details.CandidateCoverage))
		for mode, row := range diagnostic.Details.CandidateCoverage {
			if !nightCoverageModes[mode] || row.BarCount < 0 || row.BarCount > 10000 ||
				row.MissingCount < 0 || row.MissingCount > 10000 ||
				row.UnexpectedCount < 0 || row.UnexpectedCount > 10000 ||
				row.MissingIndex != nil && (*row.MissingIndex < 0 || *row.MissingIndex >= 300) {
				return nil, fmt.Errorf("diagnostic coverage is invalid")
			}
			coverage[mode] = row
		}
		details["candidate_coverage"] = coverage
	}
	writer, err := operationlog.OpenSQLite(path)
	if err != nil {
		return nil, err
	}
	defer writer.Close(context.Background())
	component := "runtime"
	switch diagnostic.Stage {
	case "night_instrument", "night_contracts", "night_session_evidence":
		component = "market"
	case "night_signal", "night_validation", "night_cash", "night_input_rehearsal":
		component = "strategy"
	}
	event := operationlog.Event{
		EventID: diagnostic.BatchID, Mode: "paper", TradingDate: diagnostic.TradingDate,
		CycleID:   "agent-paper-" + strings.ReplaceAll(diagnostic.TradingDate, "-", ""),
		Component: component, Stage: "paper-portfolio." + strings.ReplaceAll(diagnostic.Stage, "_", "-"),
		Status: "failed", ErrorCode: diagnostic.ErrorCode, OccurredAt: occurred, Details: details,
	}
	if err = writer.RecordOnce(ctx, event); err != nil {
		return nil, err
	}
	return map[string]any{"status": "diagnostic_recorded", "event_id": event.EventID,
		"trading_date": event.TradingDate, "error_code": event.ErrorCode,
		"simulation": true, "live_effect": "none"}, nil
}
