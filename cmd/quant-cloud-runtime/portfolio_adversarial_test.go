package main

import (
	"context"
	"encoding/json"
	"fmt"
	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/hosttool"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestAdversarialCloseRequiresBrokerReconciliation(t *testing.T) {
	for _, initialized := range []bool{false, true} {
		t.Run(fmt.Sprintf("initialized_%t", initialized), func(t *testing.T) {
			f := newLifecycleFixture(t, agentpaperexecution.Buy)
			if initialized {
				if _, err := reconcilePortfolioWithBroker(context.Background(), f.config, f.factory); err != nil {
					t.Fatal(err)
				}
			}
			f.update(map[string]any{"net": 1, "entry": 45000})
			f.clock(13, 43)
			result, err := closePortfolioDayWithBroker(context.Background(), f.config, f.factory)
			t.Logf("result=%v error=%v actual_net=%v submits=%d refreshes=%v", result, err, f.state()["net"], f.submissions(), f.state()["refresh_count"])
			if err == nil {
				t.Fatal("unreconciled Broker exposure was reported as a successful close")
			}
		})
	}
}

type adversarialCancelTransport struct{ f *lifecycleFixture }

func (h *adversarialCancelTransport) Run(ctx context.Context, tool string, args ...string) (hosttool.Result, error) {
	if len(args) == 0 || args[0] != "execution-submit" || !strings.Contains(strings.Join(args, " "), "-day-exit") {
		return h.f.Run(ctx, tool, args...)
	}
	script := `from tools.broker.tests import portfolio_lifecycle_fixture as f
original=f.SyntheticSDK.place_order
def first_cancel(self, *, contract, order, timeout):
    if self.state.get('cancel_close_once'):
        self.state['cancel_close_once']=False
        trades=self.state.setdefault('trades',[])
        value={'id':f'fixture-{len(trades)+1}','custom_field':order.custom_field,'action':order.action,'price':float(order.price or self.state.get('mark',45000)),'filled_at':self.at,'status':'Cancelled'}
        trades.append(value)
        self.state['submit_count']=self.state.get('submit_count',0)+1
        return self.raw_trade(value)
    return original(self,contract=contract,order=order,timeout=timeout)
f.SyntheticSDK.place_order=first_cancel
raise SystemExit(f.main())`
	argv := append([]string{"-B", "-c", script, h.f.statePath, h.f.at.Format(time.RFC3339Nano)}, args...)
	cmd := exec.CommandContext(ctx, h.f.python, argv...)
	cmd.Dir = h.f.source
	for _, key := range []string{"PATH", "SystemRoot", "WINDIR", "TEMP", "TMP"} {
		if val := os.Getenv(key); val != "" {
			cmd.Env = append(cmd.Env, key+"="+val)
		}
	}
	cmd.Env = append(cmd.Env, "PYTHONUTF8=1", "PYTHONDONTWRITEBYTECODE=1")
	out, err := cmd.CombinedOutput()
	code := 0
	if err != nil {
		if terminal, ok := err.(*exec.ExitError); ok {
			code = terminal.ExitCode()
		} else {
			return hosttool.Result{}, err
		}
	}
	var envelope map[string]any
	if json.Unmarshal(out, &envelope) != nil {
		return hosttool.Result{}, fmt.Errorf("invalid isolated output: %s", out)
	}
	if data, ok := envelope["data"].(map[string]any); ok {
		if artifact, ok := data["artifact"].(string); ok {
			relative, e := filepath.Rel(filepath.Join(h.f.root, "workspace"), artifact)
			if e != nil {
				return hosttool.Result{}, e
			}
			data["artifact"] = filepath.Join(filepath.FromSlash("/srv/aiql/paper/workspace"), relative)
		}
	}
	out, err = json.Marshal(envelope)
	return hosttool.Result{ExitCode: code, Stdout: out}, err
}
func TestAdversarialCancelledExitCanRecover(t *testing.T) {
	f := newLifecycleFixture(t, agentpaperexecution.Buy)
	host := &adversarialCancelTransport{f: f}
	f.factory = func(config agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) {
		config.HostTool = host
		b, err := agentpaperexecution.NewShioajiBroker(config)
		if err != nil {
			return nil, err
		}
		return &lifecycleBroker{ShioajiBroker: b, fixture: f}, nil
	}
	f.open(t, false)
	f.update(map[string]any{"cancel_close_once": true})
	f.clock(13, 43)
	result, err := closePortfolioDayWithBroker(context.Background(), f.config, f.factory)
	t.Logf("primary result=%v error=%v net=%v submissions=%d", result, err, f.state()["net"], f.submissions())
	if err == nil || f.state()["net"] != float64(1) {
		t.Fatal("fixture did not produce cancelled unfilled close")
	}
	f.clock(13, 44)
	f.config.CloseReason = "safety_flatten"
	result, err = closePortfolioDayWithBroker(context.Background(), f.config, f.factory)
	t.Logf("backup result=%v error=%v net=%v submissions=%d", result, err, f.state()["net"], f.submissions())
	if err != nil || f.state()["net"] != float64(0) {
		t.Fatal("confirmed cancelled exit prevented the required backup flatten")
	}
}

type adversarialInconsistentFillTransport struct{ f *lifecycleFixture }

func (h *adversarialInconsistentFillTransport) Run(ctx context.Context, tool string, args ...string) (hosttool.Result, error) {
	if len(args) == 0 || !strings.HasPrefix(args[0], "execution-") {
		return h.f.Run(ctx, tool, args...)
	}
	script := `from tools.broker.tests import portfolio_lifecycle_fixture as f
original=f.SyntheticSDK.raw_trade
def contradictory(self,value):
    trade=original(self,value)
    if value['status']=='Filled':
        trade.status.status='Cancelled'
    return trade
f.SyntheticSDK.raw_trade=contradictory
raise SystemExit(f.main())`
	argv := append([]string{"-B", "-c", script, h.f.statePath, h.f.at.Format(time.RFC3339Nano)}, args...)
	cmd := exec.CommandContext(ctx, h.f.python, argv...)
	cmd.Dir = h.f.source
	for _, key := range []string{"PATH", "SystemRoot", "WINDIR", "TEMP", "TMP"} {
		if val := os.Getenv(key); val != "" {
			cmd.Env = append(cmd.Env, key+"="+val)
		}
	}
	cmd.Env = append(cmd.Env, "PYTHONUTF8=1", "PYTHONDONTWRITEBYTECODE=1")
	out, err := cmd.CombinedOutput()
	code := 0
	if err != nil {
		if terminal, ok := err.(*exec.ExitError); ok {
			code = terminal.ExitCode()
		} else {
			return hosttool.Result{}, err
		}
	}
	var envelope map[string]any
	if json.Unmarshal(out, &envelope) != nil {
		return hosttool.Result{}, fmt.Errorf("invalid isolated output: %s", out)
	}
	if data, ok := envelope["data"].(map[string]any); ok {
		if artifact, ok := data["artifact"].(string); ok {
			relative, e := filepath.Rel(filepath.Join(h.f.root, "workspace"), artifact)
			if e != nil {
				return hosttool.Result{}, e
			}
			data["artifact"] = filepath.Join(filepath.FromSlash("/srv/aiql/paper/workspace"), relative)
		}
	}
	out, err = json.Marshal(envelope)
	return hosttool.Result{ExitCode: code, Stdout: out}, err
}

func TestAdversarialCancelledStatusWithFillCannotErasePending(t *testing.T) {
	f := newLifecycleFixture(t, agentpaperexecution.Buy)
	host := &adversarialInconsistentFillTransport{f: f}
	f.factory = func(config agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) {
		config.HostTool = host
		b, err := agentpaperexecution.NewShioajiBroker(config)
		if err != nil {
			return nil, err
		}
		return &lifecycleBroker{ShioajiBroker: b, fixture: f}, nil
	}
	result, err := openPortfolioWithBroker(context.Background(), f.config, f.factory)
	ledger := f.ledger(t)
	t.Logf("result=%v err=%v net=%v submits=%d pending=%v owned=%v", result, err, f.state()["net"], f.submissions(), ledger.Pending, ledger.State.Book().Day)
	if err == nil || ledger.Pending == nil {
		t.Fatal("contradictory cancelled+filled SDK status erased execution ownership")
	}
}
