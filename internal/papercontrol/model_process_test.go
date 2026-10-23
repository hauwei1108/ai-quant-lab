package papercontrol

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"sort"
	"strings"
	"testing"
	"time"
)

type modelProcessFixture struct {
	t                  *testing.T
	c                  *Controller
	containers         map[string]modelContainer
	calls              []Command
	removed            []string
	operation          string
	modelExit          int
	modelError         error
	onModel            func()
	onInspect          func(string, modelContainer) modelContainer
	inspectUnavailable bool
	tooMany            bool
}

func newModelProcessFixture(t *testing.T) *modelProcessFixture {
	t.Helper()
	adapterRoute(t)
	root := t.TempDir()
	f := &modelProcessFixture{t: t, containers: map[string]modelContainer{}}
	var err error
	f.c, err = NewController(Config{Root: root, StateDir: root, Runner: recoveryTestRunner(f.run), Locks: &recoveryTestLocks{held: map[string]int{}}, Now: time.Now, Configuration: map[string]string{"INVOCATION_ID": strings.Repeat("a", 32)}})
	if err != nil {
		t.Fatal(err)
	}
	return f
}

func modelTestArgs() []string {
	return []string{"premarket", "codex", "/private/input.json", "/private/output", "/private/premarket.json", "/private/context.json"}
}
func modelTestEnv(env []string, key string) string {
	for _, item := range env {
		if strings.HasPrefix(item, key+"=") {
			return strings.TrimPrefix(item, key+"=")
		}
	}
	return ""
}
func (f *modelProcessFixture) seed(invocation, operation, component string) string {
	name := modelContainerName(component, operation)
	hash := sha256.Sum256([]byte(name))
	id := hex.EncodeToString(hash[:])
	f.containers[id] = modelContainer{ID: id, Name: "/" + name, Labels: map[string]string{"aiql.paper.operation": operation, "aiql.paper.invocation": invocation, "aiql.paper.component": component}}
	return id
}

func (f *modelProcessFixture) run(ctx context.Context, command Command) (CommandResult, error) {
	f.calls = append(f.calls, command)
	if command.Name == f.c.cfg.Tools {
		if command.Args[0] != "run-model" {
			f.t.Fatal("unexpected model capability")
		}
		operation, invocation := modelTestEnv(command.Env, "AIQL_PAPER_OPERATION"), modelTestEnv(command.Env, "AIQL_PAPER_INVOCATION")
		if !controlInvocation(operation) || !controlInvocation(invocation) || operation != modelOperationID(invocation, command.Args[1:]) {
			f.t.Fatal("operation binding missing")
		}
		f.operation = operation
		f.seed(invocation, operation, "decision")
		f.seed(invocation, operation, "proxy")
		if f.onModel != nil {
			f.onModel()
		}
		return CommandResult{ExitCode: f.modelExit, Stdout: []byte("PRIVATE_MODEL_SECRET"), Stderr: []byte("PRIVATE_MODEL_SECRET")}, f.modelError
	}
	if command.Name != "docker" {
		f.t.Fatal("unexpected lifecycle command", command.Name)
	}
	deadline, ok := ctx.Deadline()
	if !ok || ctx.Err() != nil || time.Until(deadline) > modelCleanupBudget+time.Second || command.Timeout > 2*time.Second {
		f.t.Fatal("cleanup did not have an independent bounded context")
	}
	switch command.Args[0] {
	case "inspect":
		if decisionArg(command.Args, "--format") != modelContainerProjection || strings.Contains(modelContainerProjection, ".Env") {
			f.t.Fatal("inspect requested private container configuration")
		}
		target := command.Args[len(command.Args)-1]
		if f.inspectUnavailable {
			return CommandResult{ExitCode: 1, Stderr: []byte("Cannot connect PRIVATE_MODEL_SECRET")}, nil
		}
		for _, container := range f.containers {
			if container.ID == target || container.Name == "/"+target {
				if f.onInspect != nil {
					container = f.onInspect(target, container)
				}
				return recoveryTestObject(container), nil
			}
		}
		return CommandResult{ExitCode: 1, Stderr: []byte("Error: No such object: " + target)}, nil
	case "rm":
		if len(command.Args) != 3 || command.Args[1] != "-f" || !recoverySHA.MatchString(command.Args[2]) {
			f.t.Fatal("cleanup removed a mutable name or broad scope", command.Args)
		}
		id := command.Args[2]
		f.removed = append(f.removed, id)
		delete(f.containers, id)
		return CommandResult{}, nil
	case "ps":
		invocation, component := "", ""
		for i, arg := range command.Args {
			if arg == "--filter" {
				filter := command.Args[i+1]
				if strings.HasPrefix(filter, "label=aiql.paper.invocation=") {
					invocation = strings.TrimPrefix(filter, "label=aiql.paper.invocation=")
				} else if strings.HasPrefix(filter, "label=aiql.paper.component=") {
					component = strings.TrimPrefix(filter, "label=aiql.paper.component=")
				} else {
					f.t.Fatal("unbounded filter")
				}
			}
		}
		if !controlInvocation(invocation) || component != "decision" && component != "proxy" || decisionArg(command.Args, "--format") != "{{.ID}}" {
			f.t.Fatal("unbounded inventory", command.Args)
		}
		ids := []string{}
		for id, container := range f.containers {
			if container.Labels["aiql.paper.invocation"] == invocation && container.Labels["aiql.paper.component"] == component {
				ids = append(ids, id)
			}
		}
		if f.tooMany {
			ids = nil
			for i := 0; i < 9; i++ {
				hash := sha256.Sum256([]byte{byte(i)})
				ids = append(ids, hex.EncodeToString(hash[:]))
			}
		}
		sort.Strings(ids)
		return CommandResult{Stdout: []byte(strings.Join(ids, "\n"))}, nil
	}
	f.t.Fatal("unregistered cleanup operation", command.Args)
	return CommandResult{}, nil
}

func TestModelProcessAlwaysCleansExactContainersWithoutReturningPrivateOutput(t *testing.T) {
	for _, scenario := range []string{"success", "failure", "cancelled"} {
		t.Run(scenario, func(t *testing.T) {
			f := newModelProcessFixture(t)
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			if scenario == "failure" {
				f.modelExit = 1
			}
			if scenario == "cancelled" {
				f.modelError = context.DeadlineExceeded
				f.onModel = cancel
			}
			result, err := f.c.runModelCapability(ctx, 8*time.Minute, modelTestArgs()...)
			if (err == nil) != (scenario == "success") || len(f.containers) != 0 || len(f.removed) != 2 || len(result.Stdout) != 0 || len(result.Stderr) != 0 || err != nil && strings.Contains(err.Error(), "PRIVATE_MODEL_SECRET") {
				t.Fatalf("exit=%d err=%v removed=%v", result.ExitCode, err, f.removed)
			}
		})
	}
}

func TestModelProcessDoesNotDeleteForeignLabelsOrReplacementName(t *testing.T) {
	for _, scenario := range []string{"foreign_operation", "foreign_invocation", "foreign_component", "foreign_name", "name_replacement"} {
		t.Run(scenario, func(t *testing.T) {
			f := newModelProcessFixture(t)
			foreignID := strings.Repeat("f", 64)
			f.onInspect = func(target string, container modelContainer) modelContainer {
				if container.Labels["aiql.paper.component"] != "decision" {
					return container
				}
				switch scenario {
				case "foreign_operation":
					container.Labels["aiql.paper.operation"] = strings.Repeat("b", 32)
				case "foreign_invocation":
					container.Labels["aiql.paper.invocation"] = strings.Repeat("b", 32)
				case "foreign_component":
					container.Labels["aiql.paper.component"] = "unknown"
				case "foreign_name":
					container.Name = "/foreign"
				case "name_replacement":
					old := f.containers[container.ID]
					old.Name = "/renamed-old"
					f.containers[container.ID] = old
					f.containers[foreignID] = modelContainer{ID: foreignID, Name: container.Name, Labels: map[string]string{"owner": "foreign"}}
				}
				return container
			}
			_, err := f.c.runModelCapability(context.Background(), 8*time.Minute, modelTestArgs()...)
			if scenario == "name_replacement" {
				if err != nil || len(f.removed) != 2 || f.containers[foreignID].ID != foreignID {
					t.Fatal("name race deleted replacement", err, f.removed)
				}
			} else if err == nil || !modelCleanupFailure(err) || len(f.removed) != 1 || len(f.containers) != 1 {
				t.Fatal("foreign ownership deleted or hidden", err, f.removed)
			}
		})
	}
}

func TestModelProcessCleanupUnavailableIsNotMistakenForNotFound(t *testing.T) {
	f := newModelProcessFixture(t)
	f.inspectUnavailable = true
	result, err := f.c.runModelCapability(context.Background(), 8*time.Minute, modelTestArgs()...)
	if err == nil || !modelCleanupFailure(err) || len(f.removed) != 0 || result.ExitCode == 0 || strings.Contains(err.Error(), "PRIVATE_MODEL_SECRET") {
		t.Fatal("cleanup uncertainty hidden", err)
	}
	missing := newModelProcessFixture(t)
	if err = missing.c.cleanupModelOperation(context.Background(), strings.Repeat("a", 32), strings.Repeat("b", 32)); err != nil {
		t.Fatal("already absent containers not idempotent", err)
	}
}

func TestCleanupWorkerAfterKillIsInvocationScopedAndBounded(t *testing.T) {
	f := newModelProcessFixture(t)
	invocation := strings.Repeat("a", 32)
	f.seed(invocation, strings.Repeat("b", 32), "decision")
	f.seed(invocation, strings.Repeat("b", 32), "proxy")
	foreign := f.seed(strings.Repeat("c", 32), strings.Repeat("d", 32), "decision")
	other := f.seed(invocation, strings.Repeat("e", 32), "unrelated")
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	out, err := f.c.CleanupWorker(ctx, invocation)
	if err != nil || out.Status != "cleaned" || out.TransactionAuthority || out.LiveEffect != "none" || len(f.removed) != 2 || f.containers[foreign].ID != foreign || f.containers[other].ID != other {
		t.Fatalf("%+v %v", out, err)
	}
	if _, err = f.c.CleanupWorker(context.Background(), invocation); err != nil {
		t.Fatal("repeat cleanup", err)
	}
	if _, err = f.c.CleanupWorker(context.Background(), "invalid"); err == nil {
		t.Fatal("invalid invocation enumerated containers")
	}
}

func TestCleanupWorkerRejectsOversizedInventoryAndMismatchedID(t *testing.T) {
	f := newModelProcessFixture(t)
	f.tooMany = true
	if _, err := f.c.CleanupWorker(context.Background(), strings.Repeat("a", 32)); err == nil || len(f.removed) != 0 {
		t.Fatal("over-limit cleanup deleted containers")
	}
	f = newModelProcessFixture(t)
	f.seed(strings.Repeat("a", 32), strings.Repeat("b", 32), "decision")
	f.onInspect = func(_ string, c modelContainer) modelContainer { c.ID = strings.Repeat("f", 64); return c }
	if _, err := f.c.CleanupWorker(context.Background(), strings.Repeat("a", 32)); err == nil || len(f.removed) != 0 {
		t.Fatal("inspection identity drift deleted a container")
	}
}

func TestModelOperationBindsEveryArgumentAndInvocation(t *testing.T) {
	f := newModelProcessFixture(t)
	args := modelTestArgs()
	invocation := strings.Repeat("a", 32)
	first := modelOperationID(invocation, args)
	if !controlInvocation(first) || first != modelOperationID(invocation, args) {
		t.Fatal("operation identity unstable")
	}
	for i := range args {
		changed := append([]string(nil), args...)
		changed[i] += "-changed"
		if modelOperationID(invocation, changed) == first {
			t.Fatal("unbound argument", i)
		}
	}
	if modelOperationID(strings.Repeat("b", 32), args) == first {
		t.Fatal("unbound invocation")
	}
	f.c.cfg.Configuration["INVOCATION_ID"] = "invalid"
	if _, err := f.c.runModelCapability(context.Background(), time.Minute, args...); err == nil || len(f.calls) != 0 {
		t.Fatal("invalid invocation started model")
	}
}
