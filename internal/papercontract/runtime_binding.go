package papercontract

// RuntimeBinding identifies one already-approved Paper configuration. It is
// metadata, not an authorization. Each Runtime/Risk/Broker seam revalidates it.
type RuntimeBinding struct {
	ReleaseID     string `json:"release_id"`
	ContextSHA256 string `json:"context_sha256"`
	ProgramSHA256 string `json:"program_sha256"`
	ImageDigest   string `json:"image_digest"`
}
