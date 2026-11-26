# Web Resource Inspector

- Operation: download
- Source: http://127.0.0.1:49680/blockers.html
- Resources: 8
- Duplicate resources: 0

## Types

| Name | Count |
| --- | ---: |
| iframe | 1 |
| javascript | 7 |

## Domains

| Name | Count |
| --- | ---: |
| 127.0.0.1 | 8 |

## Statuses

| Name | Count |
| --- | ---: |
| blocked | 5 |
| failed | 3 |

## Document evidence

- http://127.0.0.1:49680/blockers.html · analyzed · 200 · blobs/54/54cdce32de20131c962e98220b2957b43f2cf5f0b7975c49bba6a3c41007a793 · 54cdce32de20131c962e98220b2957b43f2cf5f0b7975c49bba6a3c41007a793

## Successful resources

| Status | Resource | Evidence |
| --- | --- | --- |

## Failures and blockers

| Status | Resource or source | Reason |
| --- | --- | --- |
| blocked | http://127.0.0.1:49680/forbidden | HTTP 403 Forbidden |
| failed | http://127.0.0.1:49680/missing | HTTP 404 Not Found |
| failed | http://127.0.0.1:49680/slow | timeout: timed out |
| blocked | http://127.0.0.1:49680/scope-redirect | hostname outside allowlist: http://localhost:49680/out-of-scope |
| failed | http://127.0.0.1:49680/truncated | peer closed connection without sending complete message body (received 19 bytes, expected 39) |
| blocked | http://127.0.0.1:49680/verification | access or verification page detected |
| blocked | http://127.0.0.1:49680/challenge-header | verification challenge indicated by response headers |
| blocked | http://127.0.0.1:49680/unexpected-html | unexpected HTML for a static asset |

## Unknown resources

| Resource | Header (hex) |
| --- | --- |
