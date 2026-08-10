//go:build !windows

package windowsscm

import "errors"

var ErrNativeSCMUnsupported = errors.New("Windows native SCM adapter is unavailable on this platform")

func NativeSupported() bool                { return false }
func RunNative(string, *Controller) error  { return ErrNativeSCMUnsupported }
func Inspect(string) (Registration, error) { return Registration{}, ErrNativeSCMUnsupported }
func StartNative(string) error             { return ErrNativeSCMUnsupported }
func StopNative(string) error              { return ErrNativeSCMUnsupported }
