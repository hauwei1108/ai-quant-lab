package orchestration

import (
	"errors"
	"os"
	"testing"
	"time"
)

func TestResolveExistingFailsClosedWhenKnownReparseCannotReadlink(t *testing.T) {
	ops := fakeFilesystemOperations{
		lstatFunc: func(string) (os.FileInfo, error) {
			return reparseFileInfo{}, nil
		},
		readlinkFunc: func(string) (string, error) {
			return "", errors.New("access denied")
		},
	}

	if _, exists, err := resolveExisting(`C:\repo\alias`, ops); err == nil || exists {
		t.Fatalf("known reparse Readlink error must fail closed: exists=%t err=%v", exists, err)
	}
}

func TestResolveExistingDoesNotRequireReadlinkForOrdinaryPath(t *testing.T) {
	ops := fakeFilesystemOperations{
		lstatFunc: func(string) (os.FileInfo, error) {
			return staticFileInfo{}, nil
		},
		readlinkFunc: func(string) (string, error) {
			t.Fatal("ordinary path must not call Readlink")
			return "", nil
		},
		evalSymlinksFunc: func(path string) (string, error) {
			return path, nil
		},
		absFunc: func(path string) (string, error) {
			return path, nil
		},
	}

	resolved, exists, err := resolveExisting(`C:\repo\ordinary.txt`, ops)
	if err != nil || !exists || resolved != `C:\repo\ordinary.txt` {
		t.Fatalf("ordinary path resolved=%q exists=%t err=%v", resolved, exists, err)
	}
}

func TestResolveExistingResolvesRelativeReparseTargetWithoutHostPrivilege(t *testing.T) {
	var evaluated string
	ops := fakeFilesystemOperations{
		lstatFunc: func(string) (os.FileInfo, error) {
			return staticFileInfo{mode: os.ModeSymlink}, nil
		},
		readlinkFunc: func(string) (string, error) {
			return `..\target\x.txt`, nil
		},
		evalSymlinksFunc: func(path string) (string, error) {
			evaluated = path
			return `C:\repo\target\x.txt`, nil
		},
		absFunc: func(path string) (string, error) {
			return path, nil
		},
	}

	resolved, exists, err := resolveExisting(`C:\repo\links\alias.txt`, ops)
	if err != nil || !exists || resolved != `C:\repo\target\x.txt` {
		t.Fatalf("relative reparse target resolved=%q exists=%t err=%v", resolved, exists, err)
	}
	if evaluated != `C:\repo\target\x.txt` {
		t.Fatalf("relative target must resolve against link parent, evaluated=%q", evaluated)
	}
}

type fakeFilesystemOperations struct {
	lstatFunc        func(string) (os.FileInfo, error)
	readlinkFunc     func(string) (string, error)
	evalSymlinksFunc func(string) (string, error)
	absFunc          func(string) (string, error)
}

func (ops fakeFilesystemOperations) lstat(path string) (os.FileInfo, error) {
	return ops.lstatFunc(path)
}

func (ops fakeFilesystemOperations) readlink(path string) (string, error) {
	return ops.readlinkFunc(path)
}

func (ops fakeFilesystemOperations) evalSymlinks(path string) (string, error) {
	return ops.evalSymlinksFunc(path)
}

func (ops fakeFilesystemOperations) abs(path string) (string, error) {
	return ops.absFunc(path)
}

type staticFileInfo struct {
	mode os.FileMode
}

func (info staticFileInfo) Name() string       { return "fixture" }
func (info staticFileInfo) Size() int64        { return 0 }
func (info staticFileInfo) Mode() os.FileMode  { return info.mode }
func (info staticFileInfo) ModTime() time.Time { return time.Time{} }
func (info staticFileInfo) IsDir() bool        { return info.mode.IsDir() }
func (info staticFileInfo) Sys() any           { return nil }

type reparseFileInfo struct{ staticFileInfo }

func (reparseFileInfo) Sys() any { return windowsFileAttributes{FileAttributes: 0x400} }

type windowsFileAttributes struct {
	FileAttributes uint32
}
