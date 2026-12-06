# 0011 — Discord sources and draft review status

Status: accepted, 6 December 2026.

Community discussion on the Caduceus Discord surfaces useful hardware, layout and hazard leads before they reach a pinned upstream repository. Treating chat messages like pinned repository files would either lose those leads or present unverified conversation as confirmed fact.

Discord is a first-class `source_kind` (`discord`) with per-channel granularity (`source.caduceus-discord` at server level and `source.caduceus-discord.<channel>` per channel). A Discord source records `server` (required) and optional `channel`, `message_date`, `author_handle` and `message_url`, with `message_date`, `author_handle` and `message_url` also allowed per observation or conflict on reference entries. Freshness checks report `unsupported` for Discord sources rather than attempting unauthenticated fetches.

Claim-bearing records (`reference`, `capability`, `evidence`) and project `features` and `work_items` carry an optional `review_status` (`draft | verified`, defaulting to `verified` when omitted). Any claim whose cited sources are all `discord` must be `review_status: draft`. Discord-only `draft` reference entries may omit `upstream_detail` (`null`) or link a Discord message URL until an upstream repository section exists.

Derived reference status never promotes a `draft` entry or Discord-only observations to `camera-confirmed` or `corroborated`: Discord-only or draft entries derive `draft` unless `conflicts` is non-empty, in which case `disputed` still applies. Rendered pages show a visible "Draft, unverified (Discord)" badge, the reference index provides a toggle to filter drafts, and agent reference shards warn that draft entries are leads rather than confirmed facts.

To promote a draft to `verified`, cite a pinned upstream source or a physical-camera test from a pinned source, supply `upstream_detail` for reference entries, and set `review_status` to `verified` (or remove it to use the default).
