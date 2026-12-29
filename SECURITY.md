# Security

## Report a problem

Please don't report security problems in a public issue. Use [private reporting](https://github.com/pranavsaigandikota/OpenPronto/security/advisories/new) instead. Say which version you use and how to reproduce the problem.

## Supported versions

Only the [latest release](https://github.com/pranavsaigandikota/OpenPronto/releases/latest) gets fixes.

## Good to know

- **The installer is not signed yet.** Download it only from this repository and compare the SHA-256 checksum listed with the release.
- **Setup scripts run with `-ExecutionPolicy Bypass`.** Windows blocks unsigned PowerShell scripts by default, and this skips that check for that one run. It doesn't change your Windows setting. You can read the scripts first, in `scripts/`.
- **Pronto works with your user rights.** What it guards and what it doesn't is in the [threat model](docs/THREAT_MODEL_AND_CONTROLS.md) and the [offline guide](docs/OFFLINE_AND_ADMIN.md#what-this-does-not-cover).
