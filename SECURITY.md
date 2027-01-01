# Security and reporting

This is experimental software. No production release has received an independent security audit.

Use disposable data for the network and model examples. Local profiles may hold private material even when all peers are offline. A configured model or tracing service can see context passed to it. Never attach a profile, archive or live transcript to a report.

Send sensitive reports through the [private reporting form](https://github.com/mstits/ndn-agent-security-review/security/advisories/new). Include the repository, exact commit, operating system, expected behavior and a minimal local example using synthetic data. Keep secrets and personal information out of reports.

The [review package](https://github.com/mstits/ndn-agent-security-review) covers selected authentication and envelope code. Its tests do not assess the full application or a deployment. See the [core security model](https://github.com/mstits/ndn-svs-rs/blob/main/SECURITY.md) for trust and storage assumptions.
