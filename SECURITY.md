# Security & Privacy Policy

## Privacy-First Design

**FrameKeep** is designed to run **100% locally** on your machine:

- No photos, videos, face embeddings, transcripts, GPS coordinates, or metadata are sent to external servers or cloud APIs.
- All AI inference (InsightFace, Ollama VLMs, `faster-whisper`, `PySceneDetect`) runs locally on your CPU/GPU.
- All data (index, thumbnails, face crops, custom albums, and recoverable `Trash_Bin`) is stored locally under `.organizer_data/`.

## File Safety Guarantees

- **Reset Index (`POST /api/reset`)** only clears the SQLite database and cached thumbnails in `.organizer_data/thumbs/`. It **never** touches original media files.
- **Delete Media (`POST /api/media/delete`)** defaults to `delete_mode="trash"`, moving files to `.organizer_data/Trash_Bin/` so removals are recoverable. Permanent deletion requires explicit user selection.
- **Export / Organize (`POST /api/export`)** supports `dry_run=True` preview and non-destructive `copy` / `hardlink` modes by default.
- **RAW Files** are never modified in place; metadata is written to non-destructive `.xmp` sidecar files.

## Network Exposure

- By default, `run.py` binds exclusively to **`127.0.0.1:8765`** (localhost only).
- **Do not** expose this server directly to the public internet without adding authentication, HTTPS/TLS, and strict path allowlisting, because endpoints like `/api/fs/list`, `/api/fs/pick-native`, `/api/scan`, and `/api/media/delete` operate on local filesystem paths.

## Reporting a Vulnerability

If you discover a security vulnerability (e.g., path traversal, command injection, unsafe file deletion, XSS in caption/filename rendering, or unintended network exposure):

1. **Do not** open a public GitHub issue with exploit details.
2. Report it privately to the repository maintainer via GitHub **Security Advisories** (or the contact listed on the repository profile).
3. Include:
   - Affected file/endpoint and version/commit
   - Steps to reproduce or proof-of-concept
   - Potential impact and suggested fix (if available)

We aim to acknowledge reports within **72 hours** and address confirmed critical/high issues promptly.

## Supported Versions

| Version | Supported |
|---|---|
| `0.1.x` (current `main`) | Yes |
