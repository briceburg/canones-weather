"""Read and write JSON snapshots."""

import gzip
import json
import os
import tempfile
import zlib
from pathlib import Path


def load_snapshot(body):
    # Some HTTP endpoints omit Content-Encoding for stored gzip bytes.
    if body.startswith(b"\x1f\x8b"):
        try:
            body = gzip.decompress(body)
        except (OSError, EOFError, zlib.error) as error:
            raise ValueError("Invalid gzip snapshot") from error
    return json.loads(body)


def write_json(path, data, *, if_changed=False):
    path = Path(path)
    body = (json.dumps(data, separators=(",", ":"), allow_nan=False) + "\n").encode()
    if if_changed:
        try:
            if path.read_bytes() == body:
                return body
        except FileNotFoundError:
            pass
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = stream.name
            stream.write(body)
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)
    return body
