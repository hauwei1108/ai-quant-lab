package papercontrol

import (
	"bytes"
	"encoding/json"
	"io"
)

func decodeObject(raw []byte, target any) error {
	d := json.NewDecoder(bytes.NewReader(raw))
	if err := d.Decode(target); err != nil {
		return fail("control_response_invalid")
	}
	var extra any
	if err := d.Decode(&extra); err != io.EOF {
		return fail("control_response_invalid")
	}
	return nil
}
