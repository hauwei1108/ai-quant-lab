package toolclient

import (
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func TestPythonInvocationPreservesVirtualEnvironment(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("Linux Runtime virtualenv uses symlinks")
	}
	base, err := exec.LookPath("python")
	if err != nil {
		t.Fatal(err)
	}
	base, err = filepath.EvalSymlinks(base)
	if err != nil {
		t.Fatal(err)
	}
	venv := t.TempDir()
	bin := filepath.Join(venv, "bin")
	if err = os.Mkdir(bin, 0o750); err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(filepath.Join(venv, "pyvenv.cfg"), []byte("home = "+filepath.Dir(base)+"\ninclude-system-site-packages = true\n"), 0o640); err != nil {
		t.Fatal(err)
	}
	entry := filepath.Join(bin, "python")
	if err = os.Symlink(base, entry); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", bin+string(os.PathListSeparator)+os.Getenv("PATH"))
	python, err := canonicalPython()
	if err != nil {
		t.Fatal(err)
	}
	result, err := exec.Command(python, "-c", "import sys; print(sys.prefix)").Output()
	if err != nil || strings.TrimSpace(string(result)) != venv {
		t.Fatalf("virtualenv was bypassed: invocation=%s prefix=%s err=%v", python, result, err)
	}
	oldStyle, err := exec.Command(base, "-c", "import sys; print(sys.prefix)").Output()
	if err != nil || strings.TrimSpace(string(oldStyle)) == venv {
		t.Fatal("fixture does not reproduce the old resolved-executable bypass")
	}
}
