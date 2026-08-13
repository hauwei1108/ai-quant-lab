package diagnosticpaper

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"time"
)

const (
	ScheduledPurpose          = "system_round_trip"
	DiagnosticStrategyID      = "tmf-system-diagnostic"
	DiagnosticStrategyVersion = "1.0.0"
)

// Submission is generated only by the scheduled Operational command. It is a
// system diagnostic request, not a strategy signal or qualification record.
type Submission struct {
	SchemaVersion        int    `json:"diagnostic_paper_schema_version"`
	CycleID              string `json:"cycle_id"`
	TradingDate          string `json:"trading_date"`
	Purpose              string `json:"purpose"`
	Side                 Side   `json:"side"`
	Quantity             int    `json:"quantity"`
	ImmediateExit        bool   `json:"immediate_exit"`
	AssessmentSHA256     string `json:"assessment_sha256"`
	TaskContextSHA256    string `json:"task_context_sha256"`
	OperationalReleaseID string `json:"operational_release_id"`
	ExactImageDigest     string `json:"exact_image_digest"`
	StartLedgerSHA256    string `json:"start_ledger_sha256"`
	AutomationGateSHA256 string `json:"automation_gate_sha256"`
	ControlPlaneSHA256   string `json:"control_plane_confirmation_sha256"`
}

func NewScheduledSubmission(cycleID, assessmentSHA256, taskContextSHA256, operationalReleaseID, exactImageDigest, startLedgerSHA256, automationGateSHA256, controlPlaneSHA256 string) (Submission, []byte, error) {
	date, err := cycleDate(cycleID)
	if err != nil || !sha256Pattern.MatchString(assessmentSHA256) || !sha256Pattern.MatchString(taskContextSHA256) || !diagnosticIdentifierPattern.MatchString(operationalReleaseID) || !imageDigestPattern.MatchString(exactImageDigest) || !sha256Pattern.MatchString(startLedgerSHA256) || !sha256Pattern.MatchString(automationGateSHA256) || !sha256Pattern.MatchString(controlPlaneSHA256) {
		return Submission{}, nil, ErrInvalidRequest
	}
	submission := Submission{
		SchemaVersion: 2, CycleID: cycleID, TradingDate: date.Format(time.DateOnly),
		Purpose: ScheduledPurpose, Side: Buy, Quantity: 1, ImmediateExit: true,
		AssessmentSHA256: assessmentSHA256, TaskContextSHA256: taskContextSHA256,
		OperationalReleaseID: operationalReleaseID, ExactImageDigest: exactImageDigest,
		StartLedgerSHA256: startLedgerSHA256, AutomationGateSHA256: automationGateSHA256, ControlPlaneSHA256: controlPlaneSHA256,
	}
	raw, err := json.Marshal(submission)
	if err != nil {
		return Submission{}, nil, err
	}
	return submission, raw, nil
}

func DecodeSubmission(raw []byte) (Submission, error) {
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	var submission Submission
	if err := decoder.Decode(&submission); err != nil {
		return Submission{}, ErrInvalidRequest
	}
	var trailing any
	if err := decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return Submission{}, ErrInvalidRequest
	}
	date, err := time.Parse(time.DateOnly, submission.TradingDate)
	if err != nil || submission.SchemaVersion != 2 || submission.CycleID != "diagnostic-"+date.Format("20060102") || submission.Purpose != ScheduledPurpose || submission.Side != Buy || submission.Quantity != 1 || !submission.ImmediateExit || !sha256Pattern.MatchString(submission.AssessmentSHA256) || !sha256Pattern.MatchString(submission.TaskContextSHA256) || !diagnosticIdentifierPattern.MatchString(submission.OperationalReleaseID) || !imageDigestPattern.MatchString(submission.ExactImageDigest) || !sha256Pattern.MatchString(submission.StartLedgerSHA256) || !sha256Pattern.MatchString(submission.AutomationGateSHA256) || !sha256Pattern.MatchString(submission.ControlPlaneSHA256) {
		return Submission{}, ErrInvalidRequest
	}
	return submission, nil
}

func (s Submission) Request(resumeState string) (Request, error) {
	return fixedDiagnosticRequest(s.CycleID, s.AssessmentSHA256, resumeState)
}

func fixedDiagnosticRequest(cycleID, assessmentSHA256, resumeState string) (Request, error) {
	date, err := cycleDate(cycleID)
	if err != nil || !sha256Pattern.MatchString(assessmentSHA256) {
		return Request{}, ErrInvalidRequest
	}
	location := time.FixedZone("Asia/Taipei", 8*60*60)
	entry := time.Date(date.Year(), date.Month(), date.Day(), 8, 45, 0, 0, location)
	request := Request{
		CycleID: cycleID, TaskID: "diagnostic-paper-" + date.Format("20060102"), At: entry,
		CloseAt: entry.Add(4*time.Hour + 50*time.Minute), StrategyID: DiagnosticStrategyID,
		StrategyVersion: DiagnosticStrategyVersion, StrategyStatus: "diagnostic_paper",
		Contract: "TMFR1", Side: Buy, Quantity: 1, ProtectiveStopLossTWD: 4_000,
		AssessmentSHA256: assessmentSHA256, ResumeState: resumeState, ImmediateExit: true,
	}
	if err = validateRequest(request); err != nil {
		return Request{}, fmt.Errorf("%w: submission", err)
	}
	return request, nil
}
