// Package runtimedeploy 建立可稽核的候選 bundle 與可測的原子檔案替換。
// 對 ProgramData 或 SCM 的 Apply 在 Phase 3c authorization 前一律 fail closed。
package runtimedeploy

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/releaseauth"
	"github.com/hauwei1108/ai-quant-lab/internal/serviceplan"
	"github.com/hauwei1108/ai-quant-lab/internal/windowsscm"
)

var ErrPreflightAuthorizationRequired = errors.New("Phase 3c operational preflight authorization is required")

type BundleFile struct {
	Name   string
	Source string
}
type StageRequest struct {
	Version     string
	ReleaseID   string
	PlanSHA256  string
	StagingRoot string
	Files       []BundleFile
	DryRun      bool
}
type StageResult struct {
	BundlePath     string
	ManifestSHA256 string
	Wrote          bool
}
type manifest struct {
	SchemaVersion int            `json:"schema_version"`
	Version       string         `json:"version"`
	ReleaseID     string         `json:"release_id"`
	PlanSHA256    string         `json:"plan_sha256"`
	Files         []manifestFile `json:"files"`
}
type manifestFile struct {
	Name   string `json:"name"`
	SHA256 string `json:"sha256"`
	Bytes  int64  `json:"bytes"`
}
type ServiceRegistration struct {
	Name        string
	ServiceType string
	CommandLine string
	Account     string
	StartType   string
	State       string
}

// ProgramDataRequest 沒有 start／automatic 欄位；此 module 僅在 Service 已是
// Manual／Stopped 時，才可由已核發 capability 替換 bundle。
type ProgramDataRequest struct {
	TargetPath       string
	StagedBundlePath string
	ServiceName      string
}

type BundleReplacer interface {
	Replace(target, staged string) (string, error)
	Rollback(target, backup string) error
}
type QASmokeAuthorizationWriter interface {
	Store(path string, content []byte) error
}

// ApplyReceipt 將 replace 時驗證過的 immutable binding 留給同一 capability 的
// rollback 使用；欄位不輸出，無法由 caller 偽造。
type ApplyReceipt struct {
	backupPath string
	binding    releaseauth.Binding
}

func (r ApplyReceipt) BackupPath() string           { return r.backupPath }
func (r ApplyReceipt) Binding() releaseauth.Binding { return r.binding }

type persistedApplyReceipt struct {
	BackupPath string              `json:"backup_path"`
	Binding    releaseauth.Binding `json:"binding"`
}

// StoreApplyReceipt 只保存 rollback 必要的 non-secret binding。Rollback 仍會重新檢查
// 同一份 PreCanary capability 與 SCM Manual／Stopped gate。
func StoreApplyReceipt(path string, receipt ApplyReceipt) error {
	if path == "" || receipt.backupPath == "" || !validApplyBinding(receipt.binding) {
		return ErrPreflightAuthorizationRequired
	}
	content, err := json.Marshal(persistedApplyReceipt{BackupPath: receipt.backupPath, Binding: receipt.binding})
	if err != nil {
		return err
	}
	return os.WriteFile(path, content, 0o600)
}

func LoadApplyReceipt(path string) (ApplyReceipt, error) {
	content, err := os.ReadFile(path)
	if err != nil {
		return ApplyReceipt{}, err
	}
	var value persistedApplyReceipt
	decoder := json.NewDecoder(bytes.NewReader(content))
	decoder.DisallowUnknownFields()
	if err = decoder.Decode(&value); err != nil {
		return ApplyReceipt{}, err
	}
	var trailing any
	if err = decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return ApplyReceipt{}, errors.New("apply receipt has trailing JSON")
	}
	if value.BackupPath == "" || !validApplyBinding(value.Binding) {
		return ApplyReceipt{}, ErrPreflightAuthorizationRequired
	}
	return ApplyReceipt{backupPath: value.BackupPath, binding: value.Binding}, nil
}

func Stage(request StageRequest) (StageResult, error) {
	if !validVersion(request.Version) || !validReleaseID(request.ReleaseID) || !validSHA(request.PlanSHA256) || strings.TrimSpace(request.StagingRoot) == "" || len(request.Files) == 0 {
		return StageResult{}, errors.New("invalid staging request")
	}
	files, err := manifestFiles(request.Files)
	if err != nil {
		return StageResult{}, err
	}
	content, err := json.Marshal(manifest{SchemaVersion: 2, Version: request.Version, ReleaseID: request.ReleaseID, PlanSHA256: request.PlanSHA256, Files: files})
	if err != nil {
		return StageResult{}, err
	}
	sum := sha256.Sum256(content)
	result := StageResult{BundlePath: filepath.Join(request.StagingRoot, request.Version), ManifestSHA256: hex.EncodeToString(sum[:])}
	if request.DryRun {
		return result, nil
	}
	if isProgramData(result.BundlePath) {
		return StageResult{}, ErrPreflightAuthorizationRequired
	}
	if err := os.MkdirAll(request.StagingRoot, 0o700); err != nil {
		return StageResult{}, err
	}
	temporary, err := os.MkdirTemp(request.StagingRoot, ".candidate-")
	if err != nil {
		return StageResult{}, err
	}
	defer os.RemoveAll(temporary)
	for _, file := range request.Files {
		content, readErr := os.ReadFile(file.Source)
		if readErr != nil {
			return StageResult{}, readErr
		}
		destination := filepath.Join(temporary, filepath.FromSlash(file.Name))
		if writeErr := os.MkdirAll(filepath.Dir(destination), 0o700); writeErr != nil {
			return StageResult{}, writeErr
		}
		if writeErr := os.WriteFile(destination, content, 0o600); writeErr != nil {
			return StageResult{}, writeErr
		}
	}
	if err = os.WriteFile(filepath.Join(temporary, "manifest.json"), content, 0o600); err != nil {
		return StageResult{}, err
	}
	loaded, err := serviceplan.Load(filepath.Join(temporary, "config", "runtime.json"))
	if err != nil {
		return StageResult{}, fmt.Errorf("candidate bundle is not self-contained: %w", err)
	}
	if _, err = loaded.ExpandRange(); err != nil {
		return StageResult{}, fmt.Errorf("candidate bundle schedule plan is invalid: %w", err)
	}
	if _, err = os.Stat(result.BundlePath); err == nil {
		return StageResult{}, errors.New("candidate bundle already exists")
	}
	if err = os.Rename(temporary, result.BundlePath); err != nil {
		return StageResult{}, err
	}
	result.Wrote = true
	return result, nil
}
func ReplaceAtomically(target, staged string) (string, error) {
	if isProgramData(target) || isProgramData(staged) {
		return "", ErrPreflightAuthorizationRequired
	}
	return replaceUnchecked(target, staged)
}
func replaceUnchecked(target, staged string) (string, error) {
	if target == "" || staged == "" {
		return "", errors.New("target and staged bundle are required")
	}
	if _, err := os.Stat(staged); err != nil {
		return "", err
	}
	backup := target + ".rollback-" + time.Now().UTC().Format("20060102T150405.000000000")
	if _, err := os.Stat(target); err == nil {
		if err = os.Rename(target, backup); err != nil {
			return "", err
		}
	} else if !errors.Is(err, os.ErrNotExist) {
		return "", err
	}
	if err := os.Rename(staged, target); err != nil {
		if _, restoreErr := os.Stat(backup); restoreErr == nil {
			_ = os.Rename(backup, target)
		}
		return "", err
	}
	return backup, nil
}
func Rollback(target, backup string) error {
	if isProgramData(target) || isProgramData(backup) {
		return ErrPreflightAuthorizationRequired
	}
	return rollbackUnchecked(target, backup)
}
func rollbackUnchecked(target, backup string) error {
	if _, err := os.Stat(backup); err != nil {
		return err
	}
	failed := target + ".failed-" + time.Now().UTC().Format("20060102T150405.000000000")
	if _, err := os.Stat(target); err == nil {
		if err = os.Rename(target, failed); err != nil {
			return err
		}
	} else if !errors.Is(err, os.ErrNotExist) {
		return err
	}
	return os.Rename(backup, target)
}
func VerifyRegistration(value ServiceRegistration) error {
	wantCommand := `C:\ProgramData\AIQuantLab\bin\quant-runtime-service.exe --service --config C:\ProgramData\AIQuantLab\config\runtime.json`
	if value.Name != "AIQuantLabRuntime" || value.ServiceType != "WIN32_OWN_PROCESS" || !strings.EqualFold(strings.TrimSpace(value.CommandLine), wantCommand) || !strings.EqualFold(value.Account, `NT AUTHORITY\LocalService`) || value.StartType != "Manual" || value.State != "Stopped" {
		return errors.New("SCM registration is not the approved Manual/Stopped LocalService candidate")
	}
	return nil
}

// InspectBundle 重新計算 manifest 與每個 allowlisted file 的 SHA-256，並驗證
// staged bundle 能載入完整年度計畫。它不做任何 ProgramData 寫入。
func InspectBundle(bundlePath string) (releaseauth.Binding, error) {
	content, err := os.ReadFile(filepath.Join(bundlePath, "manifest.json"))
	if err != nil {
		return releaseauth.Binding{}, err
	}
	var value manifest
	decoder := json.NewDecoder(bytes.NewReader(content))
	decoder.DisallowUnknownFields()
	if err = decoder.Decode(&value); err != nil {
		return releaseauth.Binding{}, err
	}
	var trailing any
	if err = decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return releaseauth.Binding{}, errors.New("bundle manifest has trailing JSON")
	}
	if value.SchemaVersion != 2 || !validReleaseID(value.ReleaseID) || !validSHA(value.PlanSHA256) {
		return releaseauth.Binding{}, errors.New("bundle manifest binding is invalid")
	}
	if err = verifyBundleFiles(bundlePath, value.Files); err != nil {
		return releaseauth.Binding{}, err
	}
	loaded, err := serviceplan.Load(filepath.Join(bundlePath, "config", "runtime.json"))
	if err != nil {
		return releaseauth.Binding{}, fmt.Errorf("bundle schedule plan is invalid: %w", err)
	}
	if _, err = loaded.ExpandRange(); err != nil {
		return releaseauth.Binding{}, fmt.Errorf("bundle schedule plan is invalid: %w", err)
	}
	configSHA, ok := manifestSHA(value.Files, "config/runtime.json")
	if !ok {
		return releaseauth.Binding{}, errors.New("bundle manifest config hash is missing")
	}
	sum := sha256.Sum256(content)
	return releaseauth.Binding{ReleaseID: value.ReleaseID, PlanSHA256: value.PlanSHA256, BundleManifestSHA256: hex.EncodeToString(sum[:]), ConfigSHA256: configSHA}, nil
}

// ApplyProgramData 只允許 verified complete bundle、相同 canary capability 與
// 已核對 Manual／Stopped SCM registration 同時存在時執行 replace。沒有 start。
func ApplyProgramData(request ProgramDataRequest, capability releaseauth.PreCanaryQASmokeCapability, scm windowsscm.Adapter, replacer BundleReplacer, writer QASmokeAuthorizationWriter) (ApplyReceipt, error) {
	if request.TargetPath != `C:\ProgramData\AIQuantLab` || request.StagedBundlePath == "" || request.ServiceName != "AIQuantLabRuntime" || scm == nil {
		return ApplyReceipt{}, ErrPreflightAuthorizationRequired
	}
	registration, err := scm.Inspect(request.ServiceName)
	if err != nil {
		return ApplyReceipt{}, err
	}
	if err = VerifyRegistration(ServiceRegistration{Name: registration.Name, ServiceType: registration.ServiceType, CommandLine: registration.CommandLine, Account: registration.Account, StartType: registration.StartType, State: registration.State}); err != nil {
		return ApplyReceipt{}, err
	}
	binding, err := InspectBundle(request.StagedBundlePath)
	if err != nil {
		return ApplyReceipt{}, fmt.Errorf("complete bundle is required: %w", err)
	}
	if !capability.Allows(binding) {
		return ApplyReceipt{}, ErrPreflightAuthorizationRequired
	}
	if replacer == nil {
		replacer = programDataReplacer{}
	}
	backup, err := replacer.Replace(request.TargetPath, request.StagedBundlePath)
	if err != nil {
		return ApplyReceipt{}, err
	}
	if writer == nil {
		writer = fileQASmokeAuthorizationWriter{}
	}
	if err = writer.Store(filepath.Join(request.TargetPath, "config", "pre-canary-qa-smoke.json"), capability.Document()); err != nil {
		_ = replacer.Rollback(request.TargetPath, backup)
		return ApplyReceipt{}, err
	}
	return ApplyReceipt{backupPath: backup, binding: binding}, nil
}

// RollbackProgramData 再次確認同一 capability 與 SCM Stopped 狀態，才允許回復
// ApplyReceipt 指向的先前 bundle。
func RollbackProgramData(request ProgramDataRequest, receipt ApplyReceipt, capability releaseauth.PreCanaryQASmokeCapability, scm windowsscm.Adapter, replacer BundleReplacer) error {
	if request.TargetPath != `C:\ProgramData\AIQuantLab` || request.ServiceName != "AIQuantLabRuntime" || receipt.backupPath == "" || !capability.Allows(receipt.binding) || scm == nil {
		return ErrPreflightAuthorizationRequired
	}
	registration, err := scm.Inspect(request.ServiceName)
	if err != nil {
		return err
	}
	if err = VerifyRegistration(ServiceRegistration{Name: registration.Name, ServiceType: registration.ServiceType, CommandLine: registration.CommandLine, Account: registration.Account, StartType: registration.StartType, State: registration.State}); err != nil {
		return err
	}
	if replacer == nil {
		replacer = programDataReplacer{}
	}
	return replacer.Rollback(request.TargetPath, receipt.backupPath)
}

type programDataReplacer struct{}

func (programDataReplacer) Replace(target, staged string) (string, error) {
	return replaceUnchecked(target, staged)
}
func (programDataReplacer) Rollback(target, backup string) error {
	return rollbackUnchecked(target, backup)
}

type fileQASmokeAuthorizationWriter struct{}

func (fileQASmokeAuthorizationWriter) Store(path string, content []byte) error {
	return os.WriteFile(path, content, 0o600)
}
func manifestFiles(files []BundleFile) ([]manifestFile, error) {
	requiredNames := map[string]struct{}{"bin/quant-runtime-service.exe": {}, "config/runtime.json": {}, "config/contract.yaml": {}, "config/calendar.json": {}, "config/REGISTRY.yaml": {}}
	if len(files) != len(requiredNames) {
		return nil, errors.New("candidate bundle file set is incomplete")
	}
	seen := map[string]struct{}{}
	result := make([]manifestFile, 0, len(files))
	for _, file := range files {
		cleanName := filepath.ToSlash(filepath.Clean(file.Name))
		if cleanName == "." || cleanName == "" || filepath.IsAbs(file.Name) || cleanName == ".." || strings.HasPrefix(cleanName, "../") || file.Source == "" {
			return nil, errors.New("bundle file is invalid")
		}
		if _, ok := seen[cleanName]; ok {
			return nil, errors.New("duplicate bundle file")
		}
		if _, ok := requiredNames[cleanName]; !ok {
			return nil, errors.New("candidate bundle file is not allowlisted")
		}
		content, err := os.ReadFile(file.Source)
		if err != nil {
			return nil, err
		}
		sum := sha256.Sum256(content)
		seen[cleanName] = struct{}{}
		result = append(result, manifestFile{Name: cleanName, SHA256: hex.EncodeToString(sum[:]), Bytes: int64(len(content))})
	}
	sort.Slice(result, func(i, j int) bool { return result[i].Name < result[j].Name })
	return result, nil
}
func validVersion(value string) bool {
	return value != "" && strings.TrimSpace(value) == value && !strings.ContainsAny(value, "\\/:\x00")
}
func validReleaseID(value string) bool { return validVersion(value) }
func validApplyBinding(value releaseauth.Binding) bool {
	return validReleaseID(value.ReleaseID) && validSHA(value.PlanSHA256) && validSHA(value.BundleManifestSHA256) && validSHA(value.ConfigSHA256)
}
func validSHA(value string) bool {
	if len(value) != 64 {
		return false
	}
	for _, r := range value {
		if !(r >= '0' && r <= '9' || r >= 'a' && r <= 'f') {
			return false
		}
	}
	return true
}
func isProgramData(path string) bool {
	return strings.HasPrefix(strings.ToLower(normalize(path)), `c:\programdata\`)
}
func normalize(path string) string { return strings.ReplaceAll(filepath.Clean(path), "/", "\\") }

func verifyBundleFiles(bundlePath string, files []manifestFile) error {
	requiredNames := map[string]struct{}{"bin/quant-runtime-service.exe": {}, "config/runtime.json": {}, "config/contract.yaml": {}, "config/calendar.json": {}, "config/REGISTRY.yaml": {}}
	if len(files) != len(requiredNames) {
		return errors.New("bundle manifest file set is incomplete")
	}
	seen := map[string]struct{}{}
	for _, file := range files {
		if _, ok := requiredNames[file.Name]; !ok {
			return errors.New("bundle manifest has unapproved file")
		}
		if _, ok := seen[file.Name]; ok || !validSHA(file.SHA256) || file.Bytes < 0 {
			return errors.New("bundle manifest file is invalid")
		}
		content, err := os.ReadFile(filepath.Join(bundlePath, filepath.FromSlash(file.Name)))
		if err != nil {
			return err
		}
		sum := sha256.Sum256(content)
		if hex.EncodeToString(sum[:]) != file.SHA256 || int64(len(content)) != file.Bytes {
			return errors.New("bundle file hash drift")
		}
		seen[file.Name] = struct{}{}
	}
	return nil
}

func manifestSHA(files []manifestFile, name string) (string, bool) {
	for _, file := range files {
		if file.Name == name {
			return file.SHA256, true
		}
	}
	return "", false
}
