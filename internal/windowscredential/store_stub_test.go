//go:build !windows

package windowscredential

import (
	"context"
	"errors"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/gmailalert"
)

func TestNonWindowsCredentialStoreFailsClosed(t *testing.T) {
	store := NewStore("AIQuantLab/GmailAlert/v1")
	_, err := store.Load(context.Background())
	if !errors.Is(err, ErrWindowsCredentialManagerUnavailable) {
		t.Fatalf("load error=%v", err)
	}
	err = store.Save(context.Background(), gmailalert.Credential{})
	if !errors.Is(err, ErrWindowsCredentialManagerUnavailable) {
		t.Fatalf("save error=%v", err)
	}
}
