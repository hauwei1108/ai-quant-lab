package papercontrol

import (
	"os"
	"os/user"
	"reflect"
	"runtime"
	"strconv"
)

type installDirectoryPermissions struct {
	Mode uint32 `json:"mode"`
	UID  int    `json:"uid"`
	GID  int    `json:"gid"`
}

func installOwnership(info os.FileInfo) (int, int) {
	uid, gid := os.Getuid(), os.Getgid()
	native := reflect.Indirect(reflect.ValueOf(info.Sys()))
	if native.IsValid() && native.Kind() == reflect.Struct {
		if value := native.FieldByName("Uid"); value.IsValid() && value.CanUint() {
			uid = int(value.Uint())
		}
		if value := native.FieldByName("Gid"); value.IsValid() && value.CanUint() {
			gid = int(value.Uint())
		}
	}
	return uid, gid
}
func installRestoreOwnership(path string, file installFile) error {
	if runtime.GOOS == "windows" {
		return nil
	}
	if err := os.Chown(path, file.UID, file.GID); err != nil {
		return fail("install_file_ownership_failed")
	}
	return nil
}

func installDirectoryState(path string) (installDirectoryPermissions, error) {
	info, err := os.Lstat(path)
	if err != nil || !info.IsDir() || info.Mode()&os.ModeSymlink != 0 {
		return installDirectoryPermissions{}, fail("install_state_directory_invalid")
	}
	state := installDirectoryPermissions{Mode: uint32(info.Mode().Perm()), UID: os.Getuid(), GID: os.Getgid()}
	native := reflect.Indirect(reflect.ValueOf(info.Sys()))
	if native.IsValid() && native.Kind() == reflect.Struct {
		if v := native.FieldByName("Uid"); v.IsValid() && v.CanUint() {
			state.UID = int(v.Uint())
		}
		if v := native.FieldByName("Gid"); v.IsValid() && v.CanUint() {
			state.GID = int(v.Uint())
		}
	}
	return state, nil
}
func (i *Installer) desiredDirectoryState(before installDirectoryPermissions) (installDirectoryPermissions, error) {
	desired := before
	desired.Mode = 0710
	if runtime.GOOS == "windows" {
		desired.Mode = before.Mode
	}
	if i.root == "/" && runtime.GOOS == "linux" {
		group, err := user.LookupGroup("aiql-broker")
		if err != nil {
			return desired, fail("install_broker_group_unavailable")
		}
		gid, err := strconv.Atoi(group.Gid)
		if err != nil || gid < 0 {
			return desired, fail("install_broker_group_unavailable")
		}
		desired.UID = 0
		desired.GID = gid
	}
	return desired, nil
}
func (i *Installer) setDirectoryState(state installDirectoryPermissions) error {
	if state.Mode > 0777 {
		return fail("install_state_permissions_invalid")
	}
	if i.root == "/" && runtime.GOOS == "linux" {
		if err := os.Chown(i.state, state.UID, state.GID); err != nil {
			return fail("install_state_ownership_failed")
		}
	}
	if err := os.Chmod(i.state, os.FileMode(state.Mode)); err != nil {
		return fail("install_state_permissions_failed")
	}
	return nil
}
func (i *Installer) verifyDirectoryOwner(intent installIntent) error {
	current, err := installDirectoryState(i.state)
	if err != nil {
		return err
	}
	if current != intent.BeforeDirectory && current != intent.DesiredDirectory {
		return fail("install_state_permissions_changed")
	}
	return nil
}
