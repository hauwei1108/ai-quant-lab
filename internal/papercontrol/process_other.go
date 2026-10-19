//go:build !linux

package papercontrol

import "os/exec"

func configureProcess(command *exec.Cmd) {}
