// Command waqt is a self-hosted Islamic prayer times server.
package main

import (
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"runtime"
	_ "time/tzdata" // embed the IANA database so WAQT_TIMEZONE works in minimal images

	"github.com/Aulteran/homelab-docs/waqt/internal/version"
)

const (
	exitOK    = 0
	exitError = 1
	exitUsage = 2
)

func main() {
	os.Exit(run(os.Args[1:], os.Stdout, os.Stderr))
}

// run dispatches a subcommand and returns the process exit code. With no
// arguments it runs "serve", the default subcommand.
func run(args []string, stdout, stderr io.Writer) int {
	name := "serve"
	if len(args) > 0 {
		name, args = args[0], args[1:]
	}

	switch name {
	case "times":
		return timesCmd(args, stdout, stderr)
	case "check-config":
		return checkConfigCmd(args, stdout, stderr)
	case "serve", "healthcheck":
		return notImplemented(name, args, stderr)
	case "version":
		return versionCmd(args, stdout, stderr)
	case "help", "-h", "--help":
		usage(stdout)
		return exitOK
	default:
		fmt.Fprintf(stderr, "waqt: unknown command %q\n\n", name)
		usage(stderr)
		return exitUsage
	}
}

// noArgs parses a subcommand that takes no flags. It reports false when the
// caller should return the returned code without running the command.
func noArgs(name string, args []string, stderr io.Writer) (int, bool) {
	fs := flag.NewFlagSet("waqt "+name, flag.ContinueOnError)
	fs.SetOutput(stderr)
	if err := fs.Parse(args); err != nil {
		if errors.Is(err, flag.ErrHelp) {
			return exitOK, false
		}
		return exitUsage, false
	}
	if fs.NArg() > 0 {
		fmt.Fprintf(stderr, "waqt %s: unexpected argument %q\n", name, fs.Arg(0))
		return exitUsage, false
	}
	return exitOK, true
}

func notImplemented(name string, args []string, stderr io.Writer) int {
	if code, ok := noArgs(name, args, stderr); !ok {
		return code
	}
	fmt.Fprintf(stderr, "waqt %s: not implemented yet\n", name)
	return exitError
}

func versionCmd(args []string, stdout, stderr io.Writer) int {
	if code, ok := noArgs("version", args, stderr); !ok {
		return code
	}
	fmt.Fprintf(stdout, "waqt %s\ncommit: %s\nbuilt:  %s\ngo:     %s\n",
		version.Version, version.Commit, version.Date, runtime.Version())
	return exitOK
}

func usage(w io.Writer) {
	fmt.Fprint(w, `Usage: waqt <command> [flags]

Commands:
  serve         run the HTTP server (default)
  times         print prayer times for a day
  check-config  validate configuration and print it redacted
  healthcheck   probe the local /healthz endpoint
  version       print version and build information
`)
}
