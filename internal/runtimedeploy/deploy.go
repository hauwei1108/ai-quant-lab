// Package runtimedeploy 建立可稽核的候選 bundle 與可測的原子檔案替換。
// 對 ProgramData 或 SCM 的 Apply 在 Phase 3c authorization 前一律 fail closed。
package runtimedeploy

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/serviceplan"
)

var ErrPreflightAuthorizationRequired = errors.New("Phase 3c operational preflight authorization is required")

type BundleFile struct {
	Name   string
	Source string
}
type StageRequest struct {
	Version     string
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

func Stage(request StageRequest) (StageResult, error) {
	if !validVersion(request.Version) || strings.TrimSpace(request.StagingRoot) == "" || len(request.Files) == 0 {
		return StageResult{}, errors.New("invalid staging request")
	}
	files, err := manifestFiles(request.Files)
	if err != nil {
		return StageResult{}, err
	}
	content, err := json.Marshal(manifest{SchemaVersion: 1, Version: request.Version, Files: files})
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
func Apply() error { return ErrPreflightAuthorizationRequired }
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
func isProgramData(path string) bool {
	return strings.HasPrefix(strings.ToLower(normalize(path)), `c:\programdata\`)
}
func normalize(path string) string { return strings.ReplaceAll(filepath.Clean(path), "/", "\\") }
