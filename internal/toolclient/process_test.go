package toolclient

import (
	"context"
	"os"
	"path/filepath"
	"testing"
)

func TestProductionToolDrainsOutputBeforeProcessWait(t *testing.T) {
	root := t.TempDir()
	script := []byte("import json,sys\nsys.stderr.write('diagnostic\\n'*100)\nprint(json.dumps({'schema_version':'1','tool':'strategy','command':'list','run_id':'probe','timestamp':'2026-09-11T00:00:00Z','status':'ok','data':{'padding':'x'*65536},'evidence':[],'warnings':[],'error':None}))\n")
	for _, name := range []string{"strategy", "market"} {
		path := filepath.Join(root, "tools", name, "bin", name+".py")
		if err := os.MkdirAll(filepath.Dir(path), 0o750); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, script, 0o640); err != nil {
			t.Fatal(err)
		}
	}
	adapter, err := NewProductionAdapter(root)
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 30; i++ {
		if _, err = adapter.Run(context.Background(), Strategy, "list"); err != nil {
			t.Fatalf("iteration %d: %v", i, err)
		}
	}
}
