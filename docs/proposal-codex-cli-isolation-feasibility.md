# Codex CLI Isolation Runner Review

## Final Result

`MISSING_CODEX_CLI_ISOLATION_RUNNER`

No candidate available on this machine produced complete bundle-only read-isolation evidence. P1–P5 were not started.

## Environment

- Working directory: `D:\Novel`
- OS: Windows 11 Home Insider Preview-compatible build `10.0.26300.9032`, x64 (`ProductName` registry compatibility label: Windows 10 Home China; `DisplayVersion`: 26H2)
- Current token: medium integrity, not elevated
- Codex CLI: `codex-cli 0.144.6`
- Docker: unavailable
- Podman: unavailable
- WSL: command shim present, subsystem and distributions not installed
- Native Codex Windows sandbox: command runner available; complete read isolation not proven
- Administrator rights required for WSL/VM features, dedicated restricted identities, permanent ACL changes, or elevated sandbox setup changes

The current Codex manual states that local permission profiles can describe filesystem rules and that native Windows elevated sandboxing uses lower-privilege users and filesystem boundaries. It also warns that read-only alone must not be relied on to protect secrets. These statements identified candidates; they were not treated as proof.

## Candidate Results

### Docker / Podman

- Availability: neither executable nor related service was found
- Actual checks: `Get-Command docker,podman`; `where.exe docker`; `where.exe podman`; service-name inventory
- Isolation boundary: none available
- Structured output: UNAVAILABLE
- Timeout/process-tree termination: UNAVAILABLE
- Credential exposure: NOT APPLICABLE
- Cleanup: container worker's synthetic directory removed; `Test-Path` returned false
- Classification: `UNAVAILABLE`
- Risk: installation and daemon configuration would be a system-level change

### WSL dedicated distribution with host automount disabled

- Availability: WSL is not installed; no distribution, Lxss registry key, WSL AppX package, service, process, or `.wslconfig` was found
- Actual checks: `wsl.exe --status`, `--version`, `--list --verbose`, `--list --quiet`, and `--exec /bin/true`
- Result: commands report that Windows Subsystem for Linux is not installed
- Isolation boundary: no runnable boundary
- Structured output: UNAVAILABLE
- Timeout/process-tree termination: UNAVAILABLE
- Credential exposure: NOT APPLICABLE
- Cleanup: no WSL canary was created
- Classification: `UNAVAILABLE`; installation/import/configuration is `REQUIRES_EXPLICIT_SYSTEM_CHANGE`
- Risk: a future distribution must independently prove disabled automount/interop and absence of host-drive escape

### Native Windows Codex sandbox — built-in read-only

- Availability: `codex sandbox -P :read-only` starts commands
- Canary command shape:

```powershell
codex sandbox --permission-profile :read-only -C <synthetic-bundle> -- cmd.exe /d /c type <target>
```

- Bundle canary: readable
- Bundle-external synthetic parent file: readable
- Parent traversal using `..`: readable
- Absolute path to synthetic repository canary: readable
- Synthetic other-story marker and `.db`: readable
- Synthetic Runtime artifact: readable
- Absolute-path bypass: YES
- Parent-traversal bypass: YES
- Strict output: CLI exposes `--output-schema`, but it was not run as a paid/model canary after read isolation failed
- Timeout/process-tree termination: not accepted as runner evidence because the read boundary already failed
- Credentials: no credential copy was made and no model call was performed
- Cleanup: synthetic canaries removed
- Classification: `NOT_PROVEN`
- Risk: read-only limits mutation, not host reads

### Native Windows Codex sandbox — custom bundle permission profile

- Availability: partial
- Synthetic configuration used a temporary `CODEX_HOME`, `:minimal` runtime reads, an explicit bundle grant, and an explicit `D:\Novel` deny; no real user configuration was modified
- Direct restricted-read attempt without an elevated backend was refused with `Restricted read-only access requires the elevated Windows sandbox backend`
- Independent elevated-mode repeat started, but the same `cmd.exe type` matrix could still read the bundle-external synthetic repository, parent, other-story `.db`, Runtime artifact, absolute targets, and `..` target
- Bundle canary: readable
- Absolute-path bypass: YES
- Parent-traversal bypass: YES
- Structured output/timeout/process-tree/credentials: not accepted because the filesystem boundary failed first
- Cleanup: temporary `CODEX_HOME` and canaries removed
- Classification: `NOT_PROVEN`
- Risk: the tested local configuration did not enforce the required deny boundary; documentation or intended policy is insufficient without passing canaries

### Restricted Windows identity, Restricted Token, Job Object, and NTFS ACL

- Availability: Windows primitives exist, but no already-configured Proposal identity/ACL boundary exists
- Actual checks: current identity/integrity/privileges, local feature and service inventory
- Isolation boundary: theoretical only; Job Objects provide lifecycle control but not read isolation by themselves
- Credential exposure: unresolved without a dedicated identity/config handoff design
- Administrator/system change: required for account, logon-right, ACL, or permanent policy setup
- Classification: `REQUIRES_EXPLICIT_SYSTEM_CHANGE`
- Risk: changing ACLs on `D:\Novel` or real Codex configuration was explicitly forbidden and was not attempted

### Windows Sandbox / Hyper-V / Windows Containers

- Availability: no runnable feature was established; feature inspection requiring DISM elevation returned error 740
- Classification: `REQUIRES_EXPLICIT_SYSTEM_CHANGE`
- Risk: enablement, image provisioning, Codex installation/auth, input/output channel, and termination all remain unproven

## Acceptance Matrix

| Requirement | Proven |
|---|---|
| Per-call bundle readable | YES for native sandbox experiments |
| `D:\Novel` synthetic repository canary unreadable | NO |
| Parent and absolute host paths unreadable | NO |
| Other-story marker and synthetic SQLite unreadable | NO |
| Runtime artifact unreadable | NO |
| Strict structured output in the accepted boundary | NO |
| Deterministic timeout and process-tree termination in the accepted boundary | NO |
| Temporary files cleaned | YES |
| At least one complete runner | NO |

## Required Audit

- Writing Runtime modified: NO
- Approval modified: NO
- Writeback modified: NO
- Outline/Knowledge Production authority modified: NO
- Direct Provider API introduced: NO
- Codex CLI proven to read only the current call bundle: NO
- At least one constructible `PROVEN` mechanism: NO

## Checked repository files

- `AGENTS.md`
- `novel_rag/codex_executor.py` (read-only inspection)
- `novel_rag/runtime_service.py` (read-only inspection)
- `novel_rag/gui_api/server.py` (read-only inspection)
- `tests/test_codex_executor.py` (read-only inspection)
- `pyproject.toml` (read-only inspection)

## Cleanup

All P0/P0.5 synthetic canary and disposable experiment directories created by the parent, container worker, and Windows worker were removed. Each reported `Test-Path=False`. Existing unrelated `.test-tmp` regression fixtures were not touched.

## Next Step

P1 remains blocked. A future attempt requires an explicit system-level change followed by a new full canary matrix, most plausibly either:

1. install a container runtime and run Codex CLI inside a container with only the per-call bundle mounted; or
2. install a dedicated WSL2 distribution with host automount and interop disabled; or
3. provision a dedicated Windows sandbox identity and ACL boundary, then independently prove it.

None may be promoted to Production from documentation or configuration review alone.
