//go:build !windows

// Package windowscredential supplies the LocalService-bound credential seam.
package windowscredential

import (
	"context"
	"errors"

	"github.com/hauwei1108/ai-quant-lab/internal/gmailalert"
)

var ErrWindowsCredentialManagerUnavailable = errors.New("Windows Credential Manager is unavailable")

type Store struct{ target string }

func NewStore(target string) *Store { return &Store{target: target} }
func (*Store) Load(context.Context) (gmailalert.Credential, error) {
	return gmailalert.Credential{}, ErrWindowsCredentialManagerUnavailable
}
func (*Store) Save(context.Context, gmailalert.Credential) error {
	return ErrWindowsCredentialManagerUnavailable
}
