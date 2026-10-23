package papercontrol

import (
	"errors"
	"os"
	"path/filepath"
	"strings"
)

// hostFchown applies ownership through the open descriptor, so the file that
// was just created is the one that changes owner; tests run without root.
var hostFchown = func(file *os.File, uid, gid int) error { return file.Chown(uid, gid) }

// writeOwned publishes a small root-authored file with its reader as owner. The
// Paper container owns its workspace and could plant a symlink there, so the
// temporary file has a random name, is created exclusively, is chowned and
// chmodded through its descriptor and is renamed over the destination (a
// rename replaces a symlink entry instead of following it).
func writeOwned(path string, raw []byte, mode os.FileMode, uid, gid int) error {
	dir := filepath.Dir(path)
	if info, err := os.Lstat(dir); err != nil || !info.IsDir() {
		return errors.New("destination directory is not a directory")
	}
	nonce := recoveryNonce()
	if nonce == "" {
		return errors.New("nonce unavailable")
	}
	temporary := filepath.Join(dir, "."+filepath.Base(path)+"."+nonce[:12])
	file, err := os.OpenFile(temporary, os.O_WRONLY|os.O_CREATE|os.O_EXCL, mode)
	if err != nil {
		return err
	}
	abandon := func(err error) error {
		_ = file.Close()
		_ = os.Remove(temporary)
		return err
	}
	if _, err := file.Write(raw); err != nil {
		return abandon(err)
	}
	if err := file.Sync(); err != nil {
		return abandon(err)
	}
	if err := hostFchown(file, uid, gid); err != nil {
		return abandon(err)
	}
	if err := file.Chmod(mode); err != nil {
		return abandon(err)
	}
	if err := file.Close(); err != nil {
		_ = os.Remove(temporary)
		return err
	}
	if err := os.Rename(temporary, path); err != nil {
		_ = os.Remove(temporary)
		return err
	}
	return nil
}

// publishOwned hands a file the Paper container wrote to its reader: owner and
// mode are applied through a no-follow descriptor that must be a regular file,
// so a symlink the container planted in its writable directory is never
// followed to a host path.
func publishOwned(path string, mode os.FileMode, uid, gid int) error {
	file, err := openNoFollow(path)
	if err != nil {
		return err
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil || !info.Mode().IsRegular() {
		return errors.New("published file is not a regular file")
	}
	if err := hostFchown(file, uid, gid); err != nil {
		return err
	}
	return file.Chmod(mode)
}

// ownedDirectory creates one directory for a Runtime reader below a trusted
// root without following a symlink the Paper container could have planted in
// its writable workspace: every component below trusted is checked with Lstat,
// created when absent (with the mode and owner) and refused when it is anything
// but a real directory. Components that already exist are left as they are.
func ownedDirectory(trusted, path string, mode os.FileMode, uid, gid int) error {
	relative, err := filepath.Rel(trusted, path)
	if err != nil || relative == "." || relative == ".." || strings.HasPrefix(relative, ".."+string(filepath.Separator)) {
		return errors.New("directory outside its trusted root")
	}
	if info, err := os.Lstat(trusted); err != nil || !info.IsDir() {
		return errors.New("trusted root is not a directory")
	}
	current := trusted
	for _, component := range strings.Split(relative, string(filepath.Separator)) {
		current = filepath.Join(current, component)
		info, err := os.Lstat(current)
		if errors.Is(err, os.ErrNotExist) {
			if err := os.Mkdir(current, mode); err != nil {
				return err
			}
			if err := os.Chmod(current, mode); err != nil {
				return err
			}
			if err := hostChown(current, uid, gid); err != nil {
				return err
			}
			continue
		}
		if err != nil || !info.IsDir() {
			return errors.New("path component is not a directory")
		}
	}
	return nil
}
