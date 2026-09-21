"""Shared helpers for suites that write documents through the HTTP API.

Since T07 the note save endpoint refuses to overwrite existing bytes without a
precondition. Older suites used that endpoint as incidental setup, so they call
`post_note` here: same call shape as `client.post`, but it reads the current
fingerprint first, exactly as a real editor client must.
"""

import itertools

_counters = itertools.count()


def post_note(client, url: str, json=None, **kwargs):
    """POST a note, filling in whichever precondition the route requires.

    The read uses the *same* url string: paths in these suites are sometimes
    pre-encoded (`资料%2F顾宁.md`), and re-quoting them turns the read into a 404,
    which would make this helper send `if_absent` for a file that does exist.
    """
    if "/api/notes/" not in url:
        raise AssertionError(f"post_note only wraps /api/notes/: {url}")

    payload = dict(json or {})
    payload.setdefault("operation_id", f"setup-{next(_counters)}")

    current = client.get(url)
    fingerprint = current.json().get("content_fingerprint") if current.status_code == 200 else None
    if fingerprint:
        payload.setdefault("expected_fingerprint", fingerprint)
    else:
        payload.setdefault("if_absent", True)

    return client.post(url, json=payload, **kwargs)
