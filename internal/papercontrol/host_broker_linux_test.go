package papercontrol

import (
	"net"
	"os"
	"path/filepath"
	"testing"
)

// The listening probe reads /proc/net/unix: a bound listener counts, a stale
// socket file left by an exited gateway does not, nor does any other file.
func TestBrokerListeningTellsAListenerFromAStaleSocketFile(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "b.sock")
	if brokerListening(path) {
		t.Fatal("absent socket reported listening")
	}
	listener, err := net.Listen("unix", path)
	if err != nil {
		t.Fatal(err)
	}
	if !brokerListening(path) {
		t.Fatal("bound listener not detected")
	}
	listener.(*net.UnixListener).SetUnlinkOnClose(false)
	if err := listener.Close(); err != nil {
		t.Fatal(err)
	}
	if info, err := os.Lstat(path); err != nil || info.Mode()&os.ModeSocket == 0 {
		t.Fatalf("stale socket file should remain: %v %v", info, err)
	}
	if brokerListening(path) {
		t.Fatal("stale socket file reported listening")
	}
	plain := filepath.Join(dir, "plain")
	if err := os.WriteFile(plain, nil, 0o600); err != nil {
		t.Fatal(err)
	}
	if brokerListening(plain) {
		t.Fatal("regular file reported listening")
	}
}
