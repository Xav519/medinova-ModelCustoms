"""Compatibility shim: the digest and manifest code lives in pipeline/common/digest.py.

Model building (Phase 2) and the gate (intake, S4, verdict) must compute the
model digest with the very same code, so there is a single implementation.
"""

from pipeline.common.digest import (
    file_entries,
    git_blob_sha1,
    list_files,
    model_digest,
    read_manifest,
    sha256_file,
    verify_files,
    write_manifest,
)

__all__ = [
    "file_entries",
    "git_blob_sha1",
    "list_files",
    "model_digest",
    "read_manifest",
    "sha256_file",
    "verify_files",
    "write_manifest",
]
