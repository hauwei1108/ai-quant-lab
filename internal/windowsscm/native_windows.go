//go:build windows

package windowsscm

import (
	"context"
	"errors"
	"sync"
	"syscall"
	"unsafe"
)

var advapi32 = syscall.NewLazyDLL("advapi32.dll")
var procStartServiceCtrlDispatcher = advapi32.NewProc("StartServiceCtrlDispatcherW")
var procRegisterServiceCtrlHandlerEx = advapi32.NewProc("RegisterServiceCtrlHandlerExW")
var procSetServiceStatus = advapi32.NewProc("SetServiceStatus")
var procOpenSCManager = advapi32.NewProc("OpenSCManagerW")
var procOpenService = advapi32.NewProc("OpenServiceW")
var procStartService = advapi32.NewProc("StartServiceW")
var procControlService = advapi32.NewProc("ControlService")
var procQueryServiceConfig = advapi32.NewProc("QueryServiceConfigW")
var procQueryServiceStatusEx = advapi32.NewProc("QueryServiceStatusEx")
var procCloseServiceHandle = advapi32.NewProc("CloseServiceHandle")

type serviceTableEntry struct {
	Name      *uint16
	Procedure uintptr
}
type serviceStatus struct {
	ServiceType             uint32
	CurrentState            uint32
	ControlsAccepted        uint32
	Win32ExitCode           uint32
	ServiceSpecificExitCode uint32
	CheckPoint              uint32
	WaitHint                uint32
}
type queryServiceConfig struct {
	ServiceType      uint32
	StartType        uint32
	ErrorControl     uint32
	BinaryPathName   *uint16
	LoadOrderGroup   *uint16
	TagID            uint32
	Dependencies     *uint16
	ServiceStartName *uint16
	DisplayName      *uint16
}
type serviceStatusProcess struct {
	ServiceType, CurrentState, ControlsAccepted, Win32ExitCode, ServiceSpecificExitCode uint32
	CheckPoint, WaitHint, ProcessID, ServiceFlags                                       uint32
}
type nativeService struct {
	name       string
	controller *Controller
	handle     uintptr
}

var nativeMu sync.Mutex
var activeNative *nativeService

func NativeSupported() bool { return true }
func RunNative(name string, controller *Controller) error {
	if name == "" || controller == nil {
		return errors.New("SCM service name and controller are required")
	}
	nativeMu.Lock()
	if activeNative != nil {
		nativeMu.Unlock()
		return errors.New("only one SCM service dispatcher may run")
	}
	activeNative = &nativeService{name: name, controller: controller}
	nativeMu.Unlock()
	defer func() { nativeMu.Lock(); activeNative = nil; nativeMu.Unlock() }()
	wide, err := syscall.UTF16PtrFromString(name)
	if err != nil {
		return err
	}
	table := [2]serviceTableEntry{{Name: wide, Procedure: syscall.NewCallback(nativeServiceMain)}, {}}
	r, _, callErr := procStartServiceCtrlDispatcher.Call(uintptr(unsafe.Pointer(&table[0])))
	if r == 0 {
		return callErr
	}
	return nil
}

// Inspect 唯讀取得 SCM Registration，不提供任何狀態轉移。
func Inspect(name string) (Registration, error) {
	if name == "" {
		return Registration{}, errors.New("SCM service name is required")
	}
	manager, _, callErr := procOpenSCManager.Call(0, 0, 0x0001)
	if manager == 0 {
		return Registration{}, callErr
	}
	defer procCloseServiceHandle.Call(manager)
	wide, err := syscall.UTF16PtrFromString(name)
	if err != nil {
		return Registration{}, err
	}
	service, _, callErr := procOpenService.Call(manager, uintptr(unsafe.Pointer(wide)), 0x0001|0x0004)
	if service == 0 {
		return Registration{}, callErr
	}
	defer procCloseServiceHandle.Call(service)
	var needed uint32
	procQueryServiceConfig.Call(service, 0, 0, uintptr(unsafe.Pointer(&needed)))
	if needed == 0 {
		return Registration{}, errors.New("SCM configuration size is unavailable")
	}
	buffer := make([]byte, needed)
	r, _, callErr := procQueryServiceConfig.Call(service, uintptr(unsafe.Pointer(&buffer[0])), uintptr(needed), uintptr(unsafe.Pointer(&needed)))
	if r == 0 {
		return Registration{}, callErr
	}
	config := (*queryServiceConfig)(unsafe.Pointer(&buffer[0]))
	var process serviceStatusProcess
	var statusBytes uint32
	r, _, callErr = procQueryServiceStatusEx.Call(service, 0, uintptr(unsafe.Pointer(&process)), unsafe.Sizeof(process), uintptr(unsafe.Pointer(&statusBytes)))
	if r == 0 {
		return Registration{}, callErr
	}
	return Registration{Name: name, ServiceType: serviceTypeName(config.ServiceType), CommandLine: utf16String(config.BinaryPathName), Account: utf16String(config.ServiceStartName), StartType: startTypeName(config.StartType), State: stateName(process.CurrentState), ProcessID: int(process.ProcessID)}, nil
}

// StartNative 只送出 SCM Start control；bounded lifecycle、PID 觀察與 timeout
// 由 serviceruntime 的外部 QA controller 負責。此處不呼叫 shell 或 sc.exe。
func StartNative(name string) error {
	if name == "" {
		return errors.New("SCM service name is required")
	}
	manager, _, callErr := procOpenSCManager.Call(0, 0, 0x0001)
	if manager == 0 {
		return callErr
	}
	defer procCloseServiceHandle.Call(manager)
	wide, err := syscall.UTF16PtrFromString(name)
	if err != nil {
		return err
	}
	service, _, callErr := procOpenService.Call(manager, uintptr(unsafe.Pointer(wide)), 0x0010|0x0004)
	if service == 0 {
		return callErr
	}
	defer procCloseServiceHandle.Call(service)
	result, _, callErr := procStartService.Call(service, 0, 0)
	if result == 0 {
		return callErr
	}
	return nil
}

func StopNative(name string) error {
	if name == "" {
		return errors.New("SCM service name is required")
	}
	manager, _, callErr := procOpenSCManager.Call(0, 0, 0x0001)
	if manager == 0 {
		return callErr
	}
	defer procCloseServiceHandle.Call(manager)
	wide, err := syscall.UTF16PtrFromString(name)
	if err != nil {
		return err
	}
	service, _, callErr := procOpenService.Call(manager, uintptr(unsafe.Pointer(wide)), 0x0020|0x0004)
	if service == 0 {
		return callErr
	}
	defer procCloseServiceHandle.Call(service)
	var status serviceStatus
	result, _, callErr := procControlService.Call(service, uintptr(ControlStop), uintptr(unsafe.Pointer(&status)))
	if result == 0 {
		return callErr
	}
	return nil
}

func utf16String(pointer *uint16) string {
	if pointer == nil {
		return ""
	}
	values := make([]uint16, 0, 128)
	for offset := uintptr(0); ; offset += 2 {
		value := *(*uint16)(unsafe.Pointer(uintptr(unsafe.Pointer(pointer)) + offset))
		if value == 0 {
			return syscall.UTF16ToString(values)
		}
		values = append(values, value)
	}
}
func serviceTypeName(value uint32) string {
	if value == 0x10 {
		return "WIN32_OWN_PROCESS"
	}
	return "Unknown"
}
func startTypeName(value uint32) string {
	if value == 3 {
		return "Manual"
	}
	return "Unknown"
}
func stateName(value uint32) string {
	if value == 1 {
		return "Stopped"
	}
	if value == 2 {
		return "StartPending"
	}
	if value == 3 {
		return "StopPending"
	}
	if value == 4 {
		return "Running"
	}
	return "Unknown"
}
func nativeServiceMain(_ uintptr, _ uintptr) uintptr {
	nativeMu.Lock()
	service := activeNative
	nativeMu.Unlock()
	if service == nil {
		return 0
	}
	name, _ := syscall.UTF16PtrFromString(service.name)
	handle, _, _ := procRegisterServiceCtrlHandlerEx.Call(uintptr(unsafe.Pointer(name)), syscall.NewCallback(nativeControlHandler), 0)
	service.handle = handle
	if handle == 0 {
		return 0
	}
	service.report(StateStartPending)
	if err := service.controller.Start(context.Background()); err != nil {
		service.report(StateStopped)
		return 0
	}
	service.report(StateRunning)
	_ = service.controller.Wait(context.Background())
	service.report(StateStopped)
	return 0
}
func nativeControlHandler(control uintptr, _ uintptr, _ uintptr, _ uintptr) uintptr {
	nativeMu.Lock()
	service := activeNative
	nativeMu.Unlock()
	if service == nil {
		return 0
	}
	status := service.controller.Handle(Control(control))
	service.report(status.State)
	return 0
}
func (service *nativeService) report(state State) {
	if service.handle == 0 {
		return
	}
	accepted := uint32(0)
	if state == StateRunning {
		accepted = 1 | 4
	}
	status := serviceStatus{ServiceType: 0x10, CurrentState: uint32(state), ControlsAccepted: accepted}
	procSetServiceStatus.Call(service.handle, uintptr(unsafe.Pointer(&status)))
}
