#!/usr/bin/env python3
"""Postgres URL helpers for nbdb. The URL is read from the environment variable NB_URL, never from argv.

    _dburl.py env                 libpq variables for the URL, NUL-separated KEY=VALUE (PGHOST, PGPASSWORD, ...)
    _dburl.py field host|port|db  one part of the URL
    _dburl.py with-host HOST PORT the URL with another host and port
    _dburl.py with-login          the URL with user nudgebee_report and the password in NB_NEW_PASSWORD
"""
import ipaddress
import os
import sys
import urllib.parse as u

# URL query parameters passed on to libpq as environment variables (TLS settings included).
QUERY_ENV = {"sslmode": "PGSSLMODE", "sslrootcert": "PGSSLROOTCERT", "sslcert": "PGSSLCERT", "sslkey": "PGSSLKEY",
             "sslcrl": "PGSSLCRL", "channel_binding": "PGCHANNELBINDING", "target_session_attrs": "PGTARGETSESSIONATTRS"}


def is_loopback(host):
    if host in ("localhost", ""):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def main():
    p = u.urlsplit(os.environ["NB_URL"])
    if p.scheme not in ("postgres", "postgresql"):
        sys.exit("not a postgresql:// URL")
    cmd = sys.argv[1:]
    if cmd == ["env"]:
        q = dict(u.parse_qsl(p.query))
        vals = {"PGHOST": p.hostname, "PGPORT": p.port, "PGUSER": u.unquote(p.username or ""),
                "PGPASSWORD": u.unquote(p.password or ""), "PGDATABASE": u.unquote(p.path.lstrip("/"))}
        for k, env in QUERY_ENV.items():
            if q.get(k):
                vals[env] = q[k]
        # A database reached over the network must use TLS unless the URL says otherwise; a port-forward is local.
        if "PGSSLMODE" not in vals and not is_loopback(p.hostname or ""):
            vals["PGSSLMODE"] = "require"
        for k, v in vals.items():
            if v not in (None, ""):
                sys.stdout.write(f"{k}={v}\0")
    elif len(cmd) == 2 and cmd[0] == "field":
        print({"host": p.hostname or "", "port": p.port or 5432, "db": u.unquote(p.path.lstrip("/"))}[cmd[1]])
    elif len(cmd) == 3 and cmd[0] == "with-host":
        userinfo = p.netloc.rsplit("@", 1)[0] + "@" if "@" in p.netloc else ""
        print(u.urlunsplit((p.scheme, f"{userinfo}{cmd[1]}:{int(cmd[2])}", p.path, p.query, p.fragment)))
    elif cmd == ["with-login"]:
        # Only the allowlisted connection settings are kept: a user, password or options= in the admin URL's
        # query string must not end up in the saved file.
        pw = u.quote(os.environ["NB_NEW_PASSWORD"], safe="")
        hostport = p.netloc.rsplit("@", 1)[-1]
        q = u.urlencode([(k, v) for k, v in u.parse_qsl(p.query) if k in QUERY_ENV])
        print(u.urlunsplit((p.scheme, f"nudgebee_report:{pw}@{hostport}", p.path, q, "")))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
