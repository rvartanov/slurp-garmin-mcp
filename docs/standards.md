# Shared standards: what this project applies

Slurp garmin-mcp follows the standards that every project of the family shares. They live in two
private repositories of the maintainer: `one-ops` (way of working, security baseline,
notifications, the template for agent rules) and `design-system` (look and interface rules). This
page says which version the project was last compared with, how it meets it, and where it differs.
A stricter rule in [AGENTS.md](../AGENTS.md) wins.

## Standards applied

Last compared: 24-12-2026.

| File in `one-ops` | SHA-256 of the version applied |
|---|---|
| `docs/shared-standards.md` | `2704280a8dadce1b8b923ad4569207be27eab0c8cc8394843da98dbe7079cc0b` |
| `docs/security-baseline.md` | `85e57edb7f71eab81b66fdacd60a7d2b47db7d9d5529b3f616897ff789c053a6` |
| `docs/notifications.md` | `a05acbde685a29deaf4f1d74ab420752c81fbf7cd921c73812425b92fa1fbede` |
| `templates/AGENTS.md` | `25dca8d8c3aa234a1ea049c68a38b9149a14f1fc7d51bdd0cd264622fcfe4447` |
| `templates/CHANGELOG.md` | `187c936c2659ffaeb975534e256994c80a4605314bc3f72de81f4da9f505f99f` |

The design system is copied into `src/garmin_mcp/access/web/ds/`; its version stands in
`src/garmin_mcp/access/web/ds/DESIGN-SYSTEM-VERSION`.

**Keeping up.** A regular check in `one-ops` compares this table with its own files and reports
this repository when a file has changed. Then: read the change, close the gap here or open an
issue for it, and update the row (`sha256sum`) and the date in the same pull request.

## How the project meets them

| Standard | Here | Guarded by |
|---|---|---|
| One rules file for agents, green CI | `AGENTS.md`, `CLAUDE.md` | `tests/unit/test_standards.py` |
| Neutral names, and docs in the same pull request (2b) | `AGENTS.md`; the check reads added lines only | `tools/check_names.py`, `tests/unit/test_check_names.py` |
| Internal and public apart (3a) | The admin pages have an address of their own; the public address answers 404 to them ([admin.md](admin.md)) | `tests/unit/access/test_admin.py` |
| Agents and apps: an own token with an end date, read or write, that can be ended on its own | [oauth.md](oauth.md) | `tests/unit/access/test_oauth.py`, `tests/unit/access/test_gate.py` |
| Failed sign-ins are throttled per client and readable for fail2ban | [security.md](security.md) | `tests/unit/test_http_auth_throttle.py` |
| Session cookies, same-origin changes, security headers and content policy | `src/garmin_mcp/access/pages.py` | `tests/unit/access/test_pages.py`, `tests/unit/access/test_admin.py` |
| Garmin sessions encrypted with a 256-bit key, the key apart from the data; codes and tokens only as a hash | `src/garmin_mcp/access/store.py` | `tests/unit/access/test_oauth.py` |
| Destructive tools say so | `src/garmin_mcp/tool_annotations.py` | `tests/unit/test_tool_annotations.py`, `tests/unit/test_destructive_confirm.py` |
| Log of sign-ins, refusals and changes without secret values, kept 90 days | `src/garmin_mcp/access/store.py` | `tests/unit/access/test_admin.py` |
| Post-quantum key exchange (3f) | The server narrows nothing; the proxy and the Python of the installation decide ([security.md](security.md)) | Checked by the operator |
| Own user, restricted service | `deploy/systemd/`, `Dockerfile` | Review before the merge |
| Supply chain: a lock with hashes, pinned Actions, secret scan, dependency audit | `uv.lock`, `.github/workflows/security.yml` | The same workflow |
| House style through tokens only, texts in English and Dutch | `src/garmin_mcp/access/web/`, `src/garmin_mcp/access/pages.py` | `tests/unit/access/test_pages.py` |
| Own artwork (interface rule 46) | [brand/](../brand/README.md) | `tools/check_brand.py` |

## Where the project differs, and why

| Rule | What differs | Why |
|---|---|---|
| Security 3, second step and passkeys | The admin pages have one password, no passkey and no second step. | They belong on a private network and have short sessions; a change asks for the password again. Public exposure needs a second step first. |
| Security 4, tokens never in a URL | A URL secret and personal addresses exist. | Some clients accept only an address. [security.md](security.md) says how to limit the risk; OAuth is the better choice. |
| Security 9, backups | The project makes no backup. | Garmin holds the data. What is lost with the server is access: people sign in again. |
| CI minimum (5) | No formatter or linter over the code taken from the original project. | Reformatting makes every merge with the original project harder. |
| Languages (2) | The user docs are in English only; the pages are in English and Dutch. | The docs follow the original project. |
| Notifications (1p), AI providers (1j) | Do not apply. | The server sends no messages and uses no AI itself. |

Gaps that are not a choice are issues in this repository.
