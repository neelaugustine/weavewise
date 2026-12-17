# Security policy — Weavewise

## Reporting a vulnerability

Please report security issues privately via GitHub's **Security Advisories**
(Repository → Security → Advisories → New draft advisory) rather than opening
a public issue. Include affected version, steps to reproduce, and impact.
You can expect an acknowledgement, and credit in the release notes for
responsible reports.

## Scope notes for researchers

- Weavewise separates a **shared core database** from a per-retailer
  **Confidential Vault**. Retail prices, margins, revenue, customers and bill
  references must never cross that boundary; wholesale shared records must
  never contain a seller's unit cost. Reports demonstrating such a leak are
  in scope and treated as high priority.
- **Demo accounts are public by design** (fixed, publicly known password).
  They are intentionally restricted: no user management, no credential
  changes, no backup/restore. Testing against demo accounts is expected;
  bypassing those restrictions is a valid finding.
- The LAN deployment uses a per-launch app token distributed over the
  discovery beacon. The planned production direction is the cloud-hosted
  platform (see `Weavewise-Architecture-Report.pdf`); findings about the LAN
  token model should consider that demonstration threat model.

## Handling backups

`.wwbak` backup files are encrypted with an administrator-chosen password
(PBKDF2-SHA256-derived key, HMAC-CTR, encrypt-then-MAC). Treat them as
sensitive as the databases themselves and never commit them to version
control (they are covered by `.gitignore`).
