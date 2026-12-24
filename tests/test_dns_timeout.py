"""A DNS answer that never comes must not block every other request."""

import pytest

from aniworld_plus.config import GLOBAL_SESSION, new_http_session
from aniworld_plus.models.s_to import http as sto_http


@pytest.mark.parametrize(
    "session",
    [GLOBAL_SESSION, new_http_session({}), sto_http._new_session()],
    ids=["global", "new", "s.to"],
)
def test_lookups_end_by_themselves(session):
    resolvers = session.resolver._unconstrained
    assert resolvers
    for resolver in resolvers:
        pool = resolver._pool
        assert 0 < pool.timeout.read_timeout <= 10
        assert 0 < pool.timeout.connect_timeout <= 10
        assert pool.retries == 1
        # The timeout has no effect over HTTP/3
        assert [str(v.value) for v in pool.conn_kw["disabled_svn"]] == ["HTTP/3.0"]
