package main

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"io"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/alertstore"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"gopkg.in/yaml.v3"
)

const (
	toolName    = "report"
	toolVersion = "1.32.0"
	taipeiZone  = "Asia/Taipei"
)

var taipei, _ = time.LoadLocation(taipeiZone)

type App struct {
	Root string
	Now  func() time.Time
}

type Envelope struct {
	SchemaVersion string         `json:"schema_version"`
	Tool          string         `json:"tool"`
	ToolVersion   string         `json:"tool_version"`
	Command       string         `json:"command"`
	RunID         string         `json:"run_id"`
	Timestamp     string         `json:"timestamp"`
	Status        string         `json:"status"`
	Data          map[string]any `json:"data"`
	Evidence      []Evidence     `json:"evidence"`
	Warnings      []any          `json:"warnings"`
	Error         *ErrorPayload  `json:"error"`
}

type Evidence struct {
	Type   string `json:"type"`
	Path   string `json:"path"`
	SHA256 string `json:"sha256"`
}

type ErrorPayload struct {
	Code    string         `json:"code"`
	Message string         `json:"message"`
	Details map[string]any `json:"details"`
}

type cliFailure struct {
	ExitCode  int
	ErrorCode string
	Message   string
}

func (e *cliFailure) Error() string { return e.Message }

func failure(exitCode int, code, message string) error {
	return &cliFailure{ExitCode: exitCode, ErrorCode: code, Message: message}
}

type alertIncident struct {
	AlertSchemaVersion int             `yaml:"alert_schema_version"`
	TaskID             string          `yaml:"task_id"`
	OccurredAt         string          `yaml:"occurred_at"`
	Severity           string          `yaml:"severity"`
	Category           string          `yaml:"category"`
	Summary            string          `yaml:"summary"`
	Details            []string        `yaml:"details"`
	RecommendedAction  string          `yaml:"recommended_action"`
	DedupKey           string          `yaml:"dedup_key"`
	RecipientAlias     string          `yaml:"recipient_alias"`
	Channel            string          `yaml:"channel"`
	Evidence           []alertEvidence `yaml:"evidence"`
}

type alertEvidence struct {
	Type   string `yaml:"type"`
	Path   string `yaml:"path"`
	SHA256 string `yaml:"sha256"`
}

type taskContext struct {
	TaskID        string             `yaml:"task_id"`
	Status        string             `yaml:"status"`
	Notifications notificationPolicy `yaml:"notifications"`
}

type notificationPolicy struct {
	PreferredChannel        string `yaml:"preferred_channel"`
	Provider                string `yaml:"provider"`
	ProviderApproved        *bool  `yaml:"provider_approved"`
	ConnectionStatus        string `yaml:"connection_status"`
	ExternalDeliveryEnabled *bool  `yaml:"external_delivery_enabled"`
	RecipientAlias          string `yaml:"recipient_alias"`
	StoreRecipientAddress   *bool  `yaml:"store_recipient_address"`
}

func NewApp(root string) *App {
	if strings.TrimSpace(root) == "" {
		root, _ = os.Getwd()
	}
	return &App{Root: filepath.Clean(root), Now: time.Now}
}

func (a *App) Run(ctx context.Context, argv []string) (Envelope, int) {
	command := "parse"
	if len(argv) > 0 && strings.TrimSpace(argv[0]) != "" {
		command = argv[0]
	}
	base := a.envelope(command)
	if len(argv) == 0 {
		return a.errorEnvelope(base, 2, "invalid_input", "命令參數無效")
	}
	var data map[string]any
	var evidence []Evidence
	var err error
	switch argv[0] {
	case "alert":
		data, evidence, err = a.runAlert(ctx, argv[1:])
	case "alert-receipt":
		data, evidence, err = a.runAlertReceipt(ctx, argv[1:])
	default:
		return a.errorEnvelope(base, 2, "invalid_input", "此 Go 路由只接受 alert 或 alert-receipt")
	}
	if err != nil {
		var typed *cliFailure
		if errors.As(err, &typed) {
			return a.errorEnvelope(base, typed.ExitCode, typed.ErrorCode, typed.Message)
		}
		return a.errorEnvelope(base, 6, "internal_error", "Report Go 命令發生未預期錯誤")
	}
	base.Status = "ok"
	base.Data = data
	base.Evidence = evidence
	return base, 0
}

func (a *App) runAlert(ctx context.Context, argv []string) (map[string]any, []Evidence, error) {
	flags, err := parseFlags("alert", argv, func(fs *flag.FlagSet) {
		fs.String("incident", "", "Alert Incident YAML")
		fs.String("context", "", "Task Context YAML")
		fs.String("db", "", "Runtime SQLite override")
	})
	if err != nil {
		return nil, nil, err
	}
	incidentPath, err := a.requiredPath(flags, "incident", "Alert Incident")
	if err != nil {
		return nil, nil, err
	}
	contextPath, err := a.requiredPath(flags, "context", "任務 Context")
	if err != nil {
		return nil, nil, err
	}
	incident, incidentBytes, incidentNode, err := loadYAML[alertIncident](incidentPath, "Alert Incident")
	if err != nil {
		return nil, nil, err
	}
	task, _, contextNode, err := loadYAML[taskContext](contextPath, "任務 Context")
	if err != nil {
		return nil, nil, err
	}
	if containsForbiddenAlertData(incidentNode) || containsForbiddenAlertData(contextNode) || strings.Contains(string(incidentBytes), "@") {
		return nil, nil, failure(4, "recipient_identity_forbidden", "Alert不得保存Email地址或個人收件資訊")
	}
	severity, occurredAt, err := validateAlert(incident, task)
	if err != nil {
		return nil, nil, err
	}
	evidence, sourceHashes, err := validateEvidence(a, incident.Evidence)
	if err != nil {
		return nil, nil, err
	}
	alertID := calculateAlertID(incident.TaskID, incident.DedupKey, severity, incident.Category, sourceHashes)
	deliveryAuthorized := task.Notifications.Provider == "Gmail API OAuth" && task.Notifications.ProviderApproved != nil && *task.Notifications.ProviderApproved && task.Notifications.ConnectionStatus == "connected_and_verified" && task.Notifications.ExternalDeliveryEnabled != nil && *task.Notifications.ExternalDeliveryEnabled
	now := a.now().In(taipei)
	dbPath, err := a.resolveDatabase(flags.Get("db"))
	if err != nil {
		return nil, nil, err
	}
	store, err := a.openAlertStore(ctx, dbPath, true)
	if err != nil {
		return nil, nil, failure(4, "database_unavailable", "Runtime SQLite 無法開啟或Migration不可用")
	}
	defer store.Close()
	record, replay, err := store.Queue(ctx, alertstore.QueueInput{
		AlertID:            alertID,
		TaskID:             incident.TaskID,
		Severity:           severity,
		Category:           incident.Category,
		Summary:            incident.Summary,
		Details:            incident.Details,
		RecommendedAction:  incident.RecommendedAction,
		DeduplicationKey:   incident.DedupKey,
		DeliveryAuthorized: deliveryAuthorized,
		OccurredAt:         occurredAt,
		CreatedAt:          now,
	})
	if err != nil {
		if errors.Is(err, alertstore.ErrConflict) {
			return nil, nil, failure(7, "alert_conflict", "相同 Alert ID 的既有內容不一致")
		}
		return nil, nil, failure(6, "database_write_failed", "Alert 無法寫入 Runtime SQLite")
	}
	data := map[string]any{
		"alert_id":                    record.AlertID,
		"canonical_store":             "runtime_sqlite",
		"database":                    a.publicDatabasePath(dbPath),
		"database_schema_version":     3,
		"status":                      string(record.Status),
		"delivery_adapter":            "gmail_api_oauth",
		"delivery_status":             string(record.Status),
		"external_delivery_attempted": record.Status != alertstore.StatusPending,
		"idempotent_replay":           replay,
		"unknown_retry_policy":        "do_not_retry",
	}
	_ = incidentBytes
	return data, evidence, nil
}

func (a *App) runAlertReceipt(ctx context.Context, argv []string) (map[string]any, []Evidence, error) {
	flags, err := parseFlags("alert-receipt", argv, func(fs *flag.FlagSet) {
		fs.String("alert-id", "", "Runtime Alert ID")
		fs.String("db", "", "Runtime SQLite override")
	})
	if err != nil {
		return nil, nil, err
	}
	alertID := strings.TrimSpace(flags.Get("alert-id"))
	if alertID == "" {
		return nil, nil, failure(2, "invalid_input", "--alert-id 為必要參數")
	}
	if !validIdentifier(alertID) {
		return nil, nil, failure(2, "invalid_input", "--alert-id 格式無效")
	}
	dbPath, err := a.resolveDatabase(flags.Get("db"))
	if err != nil {
		return nil, nil, err
	}
	store, err := a.openAlertStore(ctx, dbPath, false)
	if err != nil {
		return nil, nil, failure(4, "database_unavailable", "Runtime SQLite 無法讀取")
	}
	defer store.Close()
	record, err := store.Get(ctx, alertID)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) || strings.Contains(err.Error(), "no rows") {
			return nil, nil, failure(4, "alert_not_found", "找不到指定 Alert")
		}
		return nil, nil, failure(4, "alert_not_found", "找不到指定 Alert")
	}
	delivery, err := store.GetDelivery(ctx, alertID)
	if err != nil {
		return nil, nil, failure(4, "delivery_query_failed", "無法讀取 Alert 投遞狀態")
	}
	data := map[string]any{
		"alert_id":             record.AlertID,
		"canonical_store":      "runtime_sqlite",
		"database":             a.publicDatabasePath(dbPath),
		"query_only":           true,
		"status":               string(record.Status),
		"attempt":              delivery.Attempt,
		"retryable":            delivery.Status == alertstore.StatusFailed,
		"unknown_retry_policy": "do_not_retry",
	}
	if delivery.FailureClass != "" {
		data["failure_class"] = delivery.FailureClass
	}
	if delivery.ProviderMessageIDSHA256 != "" {
		data["provider_message_id_sha256"] = delivery.ProviderMessageIDSHA256
	}
	if delivery.ProviderThreadIDSHA256 != "" {
		data["provider_thread_id_sha256"] = delivery.ProviderThreadIDSHA256
	}
	if delivery.ProviderAcceptedAt != "" {
		data["provider_accepted_at"] = delivery.ProviderAcceptedAt
	}
	return data, nil, nil
}

type parsedFlags struct{ values map[string]string }

func (f parsedFlags) Get(name string) string { return f.values[name] }

func parseFlags(command string, argv []string, define func(*flag.FlagSet)) (parsedFlags, error) {
	fs := flag.NewFlagSet(command, flag.ContinueOnError)
	fs.SetOutput(io.Discard)
	define(fs)
	if err := fs.Parse(argv); err != nil || fs.NArg() != 0 {
		return parsedFlags{}, failure(2, "invalid_input", "命令參數無效")
	}
	values := make(map[string]string)
	fs.VisitAll(func(f *flag.Flag) { values[f.Name] = f.Value.String() })
	return parsedFlags{values: values}, nil
}

func (a *App) requiredPath(flags parsedFlags, name, label string) (string, error) {
	value := strings.TrimSpace(flags.Get(name))
	if value == "" {
		return "", failure(2, "invalid_input", "--"+name+" 為必要參數")
	}
	path, err := a.resolveRepositoryPath(value)
	if err != nil {
		return "", failure(2, "artifact_not_found", label+"不存在或不在Repository內")
	}
	return path, nil
}

func (a *App) resolveRepositoryPath(value string) (string, error) {
	root, err := filepath.Abs(a.Root)
	if err != nil {
		return "", err
	}
	path := value
	if !filepath.IsAbs(path) {
		path = filepath.Join(root, path)
	}
	path, err = filepath.Abs(filepath.Clean(path))
	if err != nil || !inside(root, path) {
		return "", errors.New("repository path is outside root")
	}
	realRoot, err := filepath.EvalSymlinks(root)
	if err != nil {
		return "", err
	}
	realPath, err := filepath.EvalSymlinks(path)
	if err != nil || !inside(realRoot, realPath) {
		return "", errors.New("repository path is outside root")
	}
	info, err := os.Stat(realPath)
	if err != nil || !info.Mode().IsRegular() {
		return "", errors.New("repository file is unavailable")
	}
	return realPath, nil
}

func (a *App) resolveDatabase(value string) (string, error) {
	root, err := filepath.Abs(a.Root)
	if err != nil {
		return "", failure(4, "database_path_invalid", "Runtime SQLite 路徑無效")
	}
	if strings.TrimSpace(value) == "" {
		return filepath.Join(root, "workspace", "runtime", "ai-quant-lab.sqlite3"), nil
	}
	path := value
	if !filepath.IsAbs(path) {
		path = filepath.Join(root, path)
	}
	path, err = filepath.Abs(filepath.Clean(path))
	if err != nil || filepath.Base(path) == "." || filepath.Base(path) == "" {
		return "", failure(4, "database_path_invalid", "Runtime SQLite 路徑無效")
	}
	return path, nil
}

func (a *App) openAlertStore(ctx context.Context, path string, create bool) (*alertstore.Store, error) {
	if create {
		ops, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: path})
		if err != nil {
			return nil, err
		}
		if err = ops.Close(); err != nil {
			return nil, err
		}
	} else if _, err := os.Stat(path); err != nil {
		return nil, err
	}
	return alertstore.Open(ctx, path)
}

func validateAlert(incident alertIncident, task taskContext) (string, time.Time, error) {
	if incident.AlertSchemaVersion != 1 {
		return "", time.Time{}, failure(2, "alert_schema_invalid", "alert_schema_version必須是1")
	}
	if incident.TaskID == "" || incident.TaskID != task.TaskID || task.Status != "active" {
		return "", time.Time{}, failure(2, "alert_context_mismatch", "Alert與有效Context不一致")
	}
	severity := incident.Severity
	if severity == "major" {
		severity = "major_anomaly"
	}
	if severity != "warning" && severity != "critical" && severity != "major_anomaly" {
		return "", time.Time{}, failure(2, "alert_severity_invalid", "Alert嚴重度無效")
	}
	if incident.Category == "" || incident.Summary == "" || incident.RecommendedAction == "" || incident.DedupKey == "" || incident.RecipientAlias != "fund_manager" || incident.Channel != "email" {
		return "", time.Time{}, failure(2, "alert_content_incomplete", "Alert缺少分類、摘要、建議、去重鍵或通道")
	}
	if task.Notifications.PreferredChannel != "email" || task.Notifications.RecipientAlias != "fund_manager" || task.Notifications.StoreRecipientAddress == nil || *task.Notifications.StoreRecipientAddress {
		return "", time.Time{}, failure(4, "notification_policy_invalid", "Context缺少去識別Email通知政策")
	}
	occurredAt, err := time.Parse(time.RFC3339Nano, strings.TrimSpace(incident.OccurredAt))
	if err != nil || occurredAt.IsZero() {
		return "", time.Time{}, failure(2, "alert_timestamp_invalid", "occurred_at必須是含時區的ISO時間")
	}
	return severity, occurredAt, nil
}

func validateEvidence(a *App, items []alertEvidence) ([]Evidence, []string, error) {
	result := make([]Evidence, 0, len(items)+2)
	hashes := make([]string, 0, len(items))
	for _, item := range items {
		if strings.TrimSpace(item.Type) == "" || strings.TrimSpace(item.SHA256) == "" || len(item.SHA256) != sha256.Size*2 {
			return nil, nil, failure(2, "alert_evidence_invalid", "Alert證據必須包含類型與SHA-256")
		}
		path, err := a.resolveRepositoryPath(item.Path)
		if err != nil {
			return nil, nil, failure(4, "alert_evidence_integrity_failed", "Alert證據雜湊驗證失敗")
		}
		actual, err := digestPath(path)
		if err != nil || !strings.EqualFold(actual, item.SHA256) {
			return nil, nil, failure(4, "alert_evidence_integrity_failed", "Alert證據雜湊驗證失敗")
		}
		hashes = append(hashes, strings.ToLower(actual))
		result = append(result, Evidence{Type: item.Type, Path: a.publicRepositoryPath(path), SHA256: strings.ToLower(actual)})
	}
	sort.Strings(hashes)
	return result, hashes, nil
}

func calculateAlertID(taskID, dedupKey, severity, category string, sourceHashes []string) string {
	values := struct {
		TaskID       string   `json:"task_id"`
		DedupKey     string   `json:"dedup_key"`
		Severity     string   `json:"severity"`
		Category     string   `json:"category"`
		SourceHashes []string `json:"source_hashes"`
	}{taskID, dedupKey, severity, category, append([]string(nil), sourceHashes...)}
	encoded, _ := json.Marshal(values)
	sum := sha256.Sum256(encoded)
	return "alert-" + hex.EncodeToString(sum[:])[:20]
}

func loadYAML[T any](path, label string) (T, []byte, *yaml.Node, error) {
	var value T
	encoded, err := os.ReadFile(path)
	if err != nil {
		return value, nil, nil, failure(2, "artifact_not_found", label+"不存在")
	}
	var node yaml.Node
	if err = yaml.Unmarshal(encoded, &node); err != nil {
		return value, nil, nil, failure(4, "artifact_invalid", label+"格式無效")
	}
	if err = yaml.Unmarshal(encoded, &value); err != nil {
		return value, nil, nil, failure(4, "artifact_invalid", label+"格式無效")
	}
	return value, encoded, &node, nil
}

func containsForbiddenAlertData(node *yaml.Node) bool {
	if node == nil {
		return false
	}
	if node.Kind == yaml.DocumentNode && len(node.Content) == 1 {
		return containsForbiddenAlertData(node.Content[0])
	}
	if node.Kind == yaml.MappingNode {
		for index := 0; index+1 < len(node.Content); index += 2 {
			key, value := node.Content[index], node.Content[index+1]
			switch strings.ToLower(strings.TrimSpace(key.Value)) {
			case "to", "email", "address", "recipient_email":
				return true
			}
			if containsForbiddenAlertData(value) {
				return true
			}
		}
	}
	if node.Kind == yaml.SequenceNode {
		for _, child := range node.Content {
			if containsForbiddenAlertData(child) {
				return true
			}
		}
	}
	if node.Kind == yaml.ScalarNode && strings.Contains(node.Value, "@") {
		return true
	}
	return false
}

func digestPath(path string) (string, error) {
	encoded, err := os.ReadFile(path)
	if err != nil {
		return "", err
	}
	sum := sha256.Sum256(encoded)
	return hex.EncodeToString(sum[:]), nil
}

func validIdentifier(value string) bool {
	if value == "" || len(value) > 128 {
		return false
	}
	for index, char := range value {
		if (char >= 'A' && char <= 'Z') || (char >= 'a' && char <= 'z') || (char >= '0' && char <= '9' && index > 0) || (index > 0 && strings.ContainsRune("._:-", char)) {
			continue
		}
		if index == 0 && ((char >= 'A' && char <= 'Z') || (char >= 'a' && char <= 'z') || (char >= '0' && char <= '9')) {
			continue
		}
		return false
	}
	return true
}

func inside(root, path string) bool {
	if filepath.Clean(root) == filepath.Clean(path) {
		return true
	}
	relative, err := filepath.Rel(root, path)
	if err != nil {
		return false
	}
	return relative != ".." && !strings.HasPrefix(relative, ".."+string(filepath.Separator))
}

func (a *App) publicRepositoryPath(path string) string {
	relative, err := filepath.Rel(a.Root, path)
	if err != nil || strings.HasPrefix(relative, "..") {
		return "repository_path_unavailable"
	}
	return filepath.ToSlash(relative)
}

func (a *App) publicDatabasePath(path string) string {
	if inside(a.Root, path) {
		return a.publicRepositoryPath(path)
	}
	return "external_override"
}

func (a *App) now() time.Time {
	if a.Now == nil {
		return time.Now()
	}
	return a.Now()
}

func (a *App) envelope(command string) Envelope {
	return Envelope{
		SchemaVersion: "1",
		Tool:          toolName,
		ToolVersion:   toolVersion,
		Command:       command,
		RunID:         runID(),
		Timestamp:     a.now().In(taipei).Format(time.RFC3339Nano),
		Status:        "error",
		Data:          map[string]any{},
		Evidence:      []Evidence{},
		Warnings:      []any{},
	}
}

func (a *App) errorEnvelope(base Envelope, exitCode int, code, message string) (Envelope, int) {
	base.Status = "error"
	base.Error = &ErrorPayload{Code: code, Message: message, Details: map[string]any{}}
	return base, exitCode
}

func runID() string {
	bytes := make([]byte, 16)
	if _, err := rand.Read(bytes); err == nil {
		return hex.EncodeToString(bytes)
	}
	sum := sha256.Sum256([]byte(time.Now().UTC().Format(time.RFC3339Nano)))
	return hex.EncodeToString(sum[:16])
}

func findRepositoryRoot(start string) (string, error) {
	current, err := filepath.Abs(start)
	if err != nil {
		return "", err
	}
	for {
		if _, err = os.Stat(filepath.Join(current, "go.mod")); err == nil {
			return current, nil
		}
		parent := filepath.Dir(current)
		if parent == current {
			return "", errors.New("repository root not found")
		}
		current = parent
	}
}

func main() {
	root, err := findRepositoryRoot(mustWorkingDirectory())
	if err != nil {
		root, _ = os.Getwd()
	}
	result, code := NewApp(root).Run(context.Background(), os.Args[1:])
	encoded, _ := json.Marshal(result)
	_, _ = os.Stdout.Write(append(encoded, '\n'))
	os.Exit(code)
}

func mustWorkingDirectory() string {
	working, err := os.Getwd()
	if err != nil {
		return "."
	}
	return working
}
