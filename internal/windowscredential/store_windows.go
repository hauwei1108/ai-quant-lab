//go:build windows

package windowscredential

import (
	"context"
	"errors"
	"syscall"
	"unsafe"

	"github.com/hauwei1108/ai-quant-lab/internal/gmailalert"
)

var ErrWindowsCredentialManagerUnavailable = errors.New("Windows Credential Manager is unavailable")

const credentialTypeGeneric = 1
const credentialPersistLocalMachine = 2

var advapi32 = syscall.NewLazyDLL("advapi32.dll")
var procCredRead = advapi32.NewProc("CredReadW")
var procCredWrite = advapi32.NewProc("CredWriteW")
var procCredFree = advapi32.NewProc("CredFree")

type filetime struct{ lowDateTime, highDateTime uint32 }
type nativeCredential struct {
	Flags              uint32
	Type               uint32
	TargetName         *uint16
	Comment            *uint16
	LastWritten        filetime
	CredentialBlobSize uint32
	CredentialBlob     *byte
	Persist            uint32
	AttributeCount     uint32
	Attributes         uintptr
	TargetAlias        *uint16
	UserName           *uint16
}

type Store struct{ target string }

func NewStore(target string) *Store { return &Store{target: target} }

// Load and Save use the process' current Windows identity. A LocalService process
// therefore cannot read interactive-user credentials and vice versa.
func (s *Store) Load(ctx context.Context) (gmailalert.Credential, error) {
	if err := ctx.Err(); err != nil {
		return gmailalert.Credential{}, err
	}
	if s == nil || s.target == "" {
		return gmailalert.Credential{}, ErrWindowsCredentialManagerUnavailable
	}
	target, err := syscall.UTF16PtrFromString(s.target)
	if err != nil {
		return gmailalert.Credential{}, err
	}
	var native *nativeCredential
	r, _, callErr := procCredRead.Call(uintptr(unsafe.Pointer(target)), credentialTypeGeneric, 0, uintptr(unsafe.Pointer(&native)))
	if r == 0 {
		return gmailalert.Credential{}, callErr
	}
	defer procCredFree.Call(uintptr(unsafe.Pointer(native)))
	if native == nil || native.CredentialBlob == nil || native.CredentialBlobSize == 0 {
		return gmailalert.Credential{}, ErrWindowsCredentialManagerUnavailable
	}
	blob := unsafe.Slice(native.CredentialBlob, native.CredentialBlobSize)
	return decodeCredential(blob)
}
func (s *Store) Save(ctx context.Context, credential gmailalert.Credential) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	if s == nil || s.target == "" {
		return ErrWindowsCredentialManagerUnavailable
	}
	target, err := syscall.UTF16PtrFromString(s.target)
	if err != nil {
		return err
	}
	blob, err := encodeCredential(credential)
	if err != nil {
		return err
	}
	native := nativeCredential{Type: credentialTypeGeneric, TargetName: target, CredentialBlobSize: uint32(len(blob)), CredentialBlob: &blob[0], Persist: credentialPersistLocalMachine}
	r, _, callErr := procCredWrite.Call(uintptr(unsafe.Pointer(&native)), 0)
	if r == 0 {
		return callErr
	}
	return nil
}
