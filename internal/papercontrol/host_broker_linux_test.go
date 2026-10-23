package papercontrol

import (
	"net"
	"os"
	"path/filepath"
	"syscall"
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

// A gateway whose accept queue is full is alive and must not be restarted:
// /proc/net/unix still flags it as listening.
func TestBrokerListeningCountsAListenerWithAFullAcceptQueue(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "busy.sock")
	fd, err := syscall.Socket(syscall.AF_UNIX, syscall.SOCK_STREAM|syscall.SOCK_CLOEXEC, 0)
	if err != nil {
		t.Fatal(err)
	}
	defer syscall.Close(fd)
	if err := syscall.Bind(fd, &syscall.SockaddrUnix{Name: path}); err != nil {
		t.Fatal(err)
	}
	if err := syscall.Listen(fd, 1); err != nil {
		t.Fatal(err)
	}
	clients := []int{}
	defer func() {
		for _, client := range clients {
			_ = syscall.Close(client)
		}
	}()
	// Nobody accepts: the pending connects fill the backlog.
	for i := 0; i < 4; i++ {
		client, err := syscall.Socket(syscall.AF_UNIX, syscall.SOCK_STREAM|syscall.SOCK_NONBLOCK|syscall.SOCK_CLOEXEC, 0)
		if err != nil {
			t.Fatal(err)
		}
		clients = append(clients, client)
		if err := syscall.Connect(client, &syscall.SockaddrUnix{Name: path}); err != nil && err != syscall.EAGAIN && err != syscall.EINPROGRESS {
			t.Fatalf("connect %d: %v", i, err)
		}
	}
	if !brokerListening(path) {
		t.Fatal("a listener with a full accept queue was reported as not listening")
	}
}
