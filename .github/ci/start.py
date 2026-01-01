"""Signs this job in to the CI service, downloads the job tools and runs them.

The repository holds no secret: the job proves what it is with GitHub's own job
identity. This log is public, so it prints fixed lines and status codes only.
"""
import io
import json
import os
import subprocess
import tarfile
import time
import urllib.error
import urllib.request
from urllib.parse import quote, urlsplit

WAIT_SECONDS = 20 * 60  # for the step before this one to finish
PAUSE_SECONDS = 20


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch(url, headers, data=None):
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.build_opener(_NoRedirect).open(request, timeout=120) as response:
        return response.read()


def identity(environ, audience):
    """A new token each time: GitHub's tokens expire within minutes."""
    url = environ["ACTIONS_ID_TOKEN_REQUEST_URL"] + "&audience=" + quote(audience, safe="")
    headers = {"Authorization": "bearer " + environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]}
    return json.loads(fetch(url, headers))["value"]


def sign_in(environ, service):
    """The service's reply, or None when there is nothing for this job to do."""
    deadline = time.monotonic() + WAIT_SECONDS
    while True:
        data = json.dumps({"identity": identity(environ, service)}).encode()
        try:
            return json.loads(fetch(service + "/join", {"Content-Type": "application/json"}, data))
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code == 403:
                return None
            if exc.code != 409 or time.monotonic() >= deadline:
                raise
        time.sleep(PAUSE_SECONDS)


def main(environ=os.environ):
    service = environ.get("CI_SERVICE_URL", "").rstrip("/")
    parts = urlsplit(service)
    if parts.scheme != "https" and parts.hostname != "127.0.0.1":
        print("CI_SERVICE_URL is not set to an https address")
        return 1
    temp = environ["RUNNER_TEMP"]
    try:
        reply = sign_in(environ, service)
        if reply is None:
            print("nothing to do")
            return 0
        bundle = fetch(service + "/bundle", {"Authorization": "Bearer " + reply["token"]})
        tools = os.path.join(temp, "tools")
        with tarfile.open(fileobj=io.BytesIO(bundle)) as archive:
            archive.extractall(tools, filter="data")
    except urllib.error.HTTPError as exc:
        exc.close()
        print(f"could not start: HTTP {exc.code}")
        return 1
    except (OSError, ValueError, KeyError, tarfile.TarError) as exc:
        print(f"could not start: {type(exc).__name__}")
        return 1
    joined = os.path.join(temp, "joined.json")
    with open(os.open(joined, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
        json.dump(reply, out)
    return subprocess.call(["bash", os.path.join(tools, "scripts/runner/job.sh"), joined,
                            service, environ["GITHUB_WORKSPACE"]], env=dict(environ))


if __name__ == "__main__":
    raise SystemExit(main())
