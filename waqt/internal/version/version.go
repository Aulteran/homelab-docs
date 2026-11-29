// Package version holds build metadata. The variables are overridden at link
// time with -ldflags "-X ...".
package version

var (
	// Version is the release version, derived from the waqt-v* git tag.
	Version = "dev"
	// Commit is the short git commit the binary was built from.
	Commit = "unknown"
	// Date is the UTC build timestamp in RFC 3339 form.
	Date = "unknown"
)
