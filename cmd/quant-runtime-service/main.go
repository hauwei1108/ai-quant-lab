// quant-runtime-service is an offline candidate host only.  It does not
// install a Windows Service or configure any formal schedule.
package main

import (
	"context"
	"os"
	"os/signal"
	"syscall"

	"github.com/hauwei1108/ai-quant-lab/internal/runtimehost"
)

type idleTask struct{}

func (idleTask) Run(ctx context.Context) error { <-ctx.Done(); return nil }

func main() {
	host, err := runtimehost.New(idleTask{})
	if err != nil {
		os.Exit(1)
	}
	if err = host.Start(context.Background()); err != nil {
		os.Exit(1)
	}
	signals := make(chan os.Signal, 1)
	signal.Notify(signals, os.Interrupt, syscall.SIGTERM)
	<-signals
	if host.Stop(context.Background()) != nil {
		os.Exit(1)
	}
}
