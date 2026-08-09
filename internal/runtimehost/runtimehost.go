// Package runtimehost provides the in-process lifecycle of the offline Go
// runtime candidate.  It deliberately contains no Windows Service installer or
// registry mutation.
package runtimehost

import (
	"context"
	"fmt"
	"sync"
)

type Task interface{ Run(context.Context) error }

type Health struct {
	State             string
	OperationalEffect string
}

type Host struct {
	task   Task
	mu     sync.RWMutex
	state  string
	cancel context.CancelFunc
	done   chan struct{}
}

func New(task Task) (*Host, error) {
	if task == nil {
		return nil, fmt.Errorf("runtime host task is required")
	}
	return &Host{task: task, state: "new"}, nil
}

func (h *Host) Start(parent context.Context) error {
	if err := parent.Err(); err != nil {
		return err
	}
	h.mu.Lock()
	defer h.mu.Unlock()
	if h.state != "new" && h.state != "stopped" {
		return fmt.Errorf("runtime host is already %s", h.state)
	}
	ctx, cancel := context.WithCancel(parent)
	h.cancel = cancel
	h.done = make(chan struct{})
	h.state = "running"
	go h.run(ctx, h.done)
	return nil
}

func (h *Host) Stop(ctx context.Context) error {
	h.mu.RLock()
	cancel, done, state := h.cancel, h.done, h.state
	h.mu.RUnlock()
	if state == "new" || state == "stopped" {
		return nil
	}
	cancel()
	select {
	case <-done:
		return nil
	case <-ctx.Done():
		return ctx.Err()
	}
}

func (h *Host) Health() Health {
	h.mu.RLock()
	defer h.mu.RUnlock()
	return Health{State: h.state, OperationalEffect: "none"}
}

func (h *Host) run(ctx context.Context, done chan struct{}) {
	err := h.task.Run(ctx)
	h.mu.Lock()
	if err != nil {
		h.state = "failed"
	} else {
		h.state = "stopped"
	}
	h.mu.Unlock()
	close(done)
}
