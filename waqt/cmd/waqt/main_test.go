package main

import (
	"bytes"
	"runtime"
	"strings"
	"testing"

	"github.com/Aulteran/homelab-docs/waqt/internal/version"
)

func TestRun(t *testing.T) {
	// Empty means unset: make serve fail fast regardless of the host environment.
	for _, k := range []string{"WAQT_LATITUDE", "WAQT_LONGITUDE", "WAQT_TIMEZONE", "WAQT_CONFIG"} {
		t.Setenv(k, "")
	}
	tests := []struct {
		name     string
		args     []string
		wantCode int
		wantOut  []string
		wantErr  []string
	}{
		{name: "version", args: []string{"version"}, wantCode: 0,
			wantOut: []string{version.Version, version.Commit, version.Date, runtime.Version()}},
		{name: "help", args: []string{"help"}, wantCode: 0, wantOut: []string{"Usage: waqt"}},
		{name: "unknown command", args: []string{"bogus"}, wantCode: 2,
			wantErr: []string{`unknown command "bogus"`, "Usage: waqt"}},
		{name: "version rejects extra argument", args: []string{"version", "x"}, wantCode: 2,
			wantErr: []string{`unexpected argument "x"`}},
		{name: "serve needs configuration", args: []string{"serve"}, wantCode: 1,
			wantErr: []string{"invalid configuration"}},
		{name: "default is serve", args: nil, wantCode: 1,
			wantErr: []string{"invalid configuration"}},
		{name: "serve rejects extra argument", args: []string{"serve", "x"}, wantCode: 2,
			wantErr: []string{`unexpected argument "x"`}},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			var out, errb bytes.Buffer
			code := run(tt.args, &out, &errb)
			if code != tt.wantCode {
				t.Fatalf("exit code = %d, want %d (stderr %q)", code, tt.wantCode, errb.String())
			}
			for _, want := range tt.wantOut {
				if !strings.Contains(out.String(), want) {
					t.Errorf("stdout %q missing %q", out.String(), want)
				}
			}
			for _, want := range tt.wantErr {
				if !strings.Contains(errb.String(), want) {
					t.Errorf("stderr %q missing %q", errb.String(), want)
				}
			}
		})
	}
}
