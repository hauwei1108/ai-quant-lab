//go:build !linux

package papercontrol

import "os"

// Production Host control is Linux ARM64. Other platforms support private
// fixture execution but cannot assert another process has terminated.
func deploymentCurrentProcess() (recoveryObject, error) {
	return recoveryObject{"pid": os.Getpid(), "start": "private-host-process"}, nil
}
func deploymentProcessStopped(recoveryObject) (bool, error) {
	return false, fail("paper_operation_process_unknown")
}
