// Package windowsscm 將 Windows SCM callback 收斂到小型 Controller interface。
// 它只接受 SCM 傳入的 STOP、SHUTDOWN 與 INTERROGATE；沒有 Start 或 Automatic 操作。
package windowsscm

import (
	"context"
	"errors"
	"fmt"
	"sync"
)

type Runtime interface{ Run(context.Context) error }
type Control uint32

const (
	ControlStop        Control = 1
	ControlInterrogate Control = 4
	ControlShutdown    Control = 5
)

func (c Control) String() string {
	switch c {
	case ControlStop:
		return "STOP"
	case ControlInterrogate:
		return "INTERROGATE"
	case ControlShutdown:
		return "SHUTDOWN"
	default:
		return "UNKNOWN"
	}
}

type State uint32

const (
	StateStopped      State = 1
	StateStartPending State = 2
	StateStopPending  State = 3
	StateRunning      State = 4
)

type Status struct {
	State          State
	AcceptStop     bool
	AcceptShutdown bool
}
type Registration struct {
	Name        string
	ServiceType string
	CommandLine string
	Account     string
	StartType   string
	State       string
	ProcessID   int
}

// Adapter 是可替換、可模擬的 Windows SCM seam。正式環境使用
// NativeAdapter；測試可使用不具外部副作用的記憶體 adapter。
type Adapter interface {
	Run(string, *Controller) error
	Inspect(string) (Registration, error)
}

// QAAdapter 是 external bounded zero-transaction smoke 唯一允許的 SCM control
// surface。它只有 Inspect 與 Start，沒有安裝、Automatic、Canary 或交易操作。
type QAAdapter interface {
	Inspect(string) (Registration, error)
	Start(string) error
	Stop(string) error
}

type NativeAdapter struct{}

func (NativeAdapter) Run(name string, controller *Controller) error {
	return RunNative(name, controller)
}
func (NativeAdapter) Inspect(name string) (Registration, error) { return Inspect(name) }
func (NativeAdapter) Start(name string) error                   { return StartNative(name) }
func (NativeAdapter) Stop(name string) error                    { return StopNative(name) }

type Controller struct {
	runtime Runtime
	mu      sync.RWMutex
	state   State
	cancel  context.CancelFunc
	done    chan struct{}
	runErr  error
}

func NewController(runtime Runtime) (*Controller, error) {
	if runtime == nil {
		return nil, errors.New("SCM runtime is required")
	}
	return &Controller{runtime: runtime, state: StateStopped}, nil
}
func (c *Controller) Start(parent context.Context) error {
	if err := parent.Err(); err != nil {
		return err
	}
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.state != StateStopped {
		return fmt.Errorf("SCM controller is already %d", c.state)
	}
	ctx, cancel := context.WithCancel(parent)
	c.cancel = cancel
	c.done = make(chan struct{})
	c.state = StateRunning
	go c.run(ctx, c.done)
	return nil
}
func (c *Controller) Handle(control Control) Status {
	c.mu.Lock()
	if control == ControlStop || control == ControlShutdown {
		if c.state == StateRunning {
			c.state = StateStopPending
			if c.cancel != nil {
				c.cancel()
			}
		}
	}
	status := c.statusLocked()
	c.mu.Unlock()
	return status
}
func (c *Controller) Status() Status { c.mu.RLock(); defer c.mu.RUnlock(); return c.statusLocked() }
func (c *Controller) Wait(ctx context.Context) error {
	c.mu.RLock()
	done := c.done
	state := c.state
	c.mu.RUnlock()
	if done == nil || state == StateStopped {
		return nil
	}
	select {
	case <-done:
		c.mu.RLock()
		defer c.mu.RUnlock()
		return c.runErr
	case <-ctx.Done():
		return ctx.Err()
	}
}
func (c *Controller) run(ctx context.Context, done chan struct{}) {
	err := c.runtime.Run(ctx)
	c.mu.Lock()
	c.runErr = err
	c.state = StateStopped
	c.mu.Unlock()
	close(done)
}
func (c *Controller) statusLocked() Status {
	return Status{State: c.state, AcceptStop: c.state == StateRunning, AcceptShutdown: c.state == StateRunning}
}
