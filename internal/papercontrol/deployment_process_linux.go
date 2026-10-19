//go:build linux

package papercontrol

import (
	"errors"
	"os"
	"path/filepath"
	"strconv"
	"strings"
)

func deploymentProcessStart(pid int) (string, error) {
	raw, err := os.ReadFile(filepath.Join("/proc", strconv.Itoa(pid), "stat"))
	if err != nil {
		return "", err
	}
	end := strings.LastIndexByte(string(raw), ')')
	if end < 0 {
		return "", fail("paper_operation_process_unknown")
	}
	fields := strings.Fields(string(raw[end+1:]))
	if len(fields) < 20 {
		return "", fail("paper_operation_process_unknown")
	}
	if _, err := strconv.ParseUint(fields[19], 10, 64); err != nil {
		return "", fail("paper_operation_process_unknown")
	}
	return fields[19], nil
}
func deploymentCurrentProcess() (recoveryObject, error) {
	start, err := deploymentProcessStart(os.Getpid())
	if err != nil {
		return nil, fail("paper_operation_process_unknown")
	}
	return recoveryObject{"pid": os.Getpid(), "start": start}, nil
}
func deploymentProcessStopped(value recoveryObject) (bool, error) {
	pid, ok := recoveryInt(value["pid"])
	start := recoveryString(value, "start")
	if !ok || pid <= 0 || pid > 2147483647 || start == "" {
		return false, fail("paper_operation_process_unknown")
	}
	actual, err := deploymentProcessStart(int(pid))
	if errors.Is(err, os.ErrNotExist) {
		return true, nil
	}
	if err != nil {
		return false, fail("paper_operation_process_unknown")
	}
	return actual != start, nil
}
