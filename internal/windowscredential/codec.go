package windowscredential

import (
	"encoding/json"
	"strings"

	"github.com/hauwei1108/ai-quant-lab/internal/gmailalert"
)

const maxCredentialBlobSize = 2560

func encodeCredential(credential gmailalert.Credential) ([]byte, error) {
	if credential.ClientID == "" || credential.RefreshToken == "" || credential.RecipientAlias == "" || credential.RecipientAddress == "" || strings.ContainsAny(credential.RecipientAddress, "\r\n") || len(credential.GrantedScopes) == 0 {
		return nil, ErrWindowsCredentialManagerUnavailable
	}
	blob, err := json.Marshal(credential)
	if err != nil || len(blob) == 0 || len(blob) > maxCredentialBlobSize {
		return nil, ErrWindowsCredentialManagerUnavailable
	}
	return blob, nil
}

func decodeCredential(blob []byte) (gmailalert.Credential, error) {
	if len(blob) == 0 || len(blob) > maxCredentialBlobSize {
		return gmailalert.Credential{}, ErrWindowsCredentialManagerUnavailable
	}
	var credential gmailalert.Credential
	if err := json.Unmarshal(blob, &credential); err != nil {
		return gmailalert.Credential{}, ErrWindowsCredentialManagerUnavailable
	}
	encoded, err := encodeCredential(credential)
	if err != nil || len(encoded) == 0 {
		return gmailalert.Credential{}, ErrWindowsCredentialManagerUnavailable
	}
	return credential, nil
}
