"""End-to-end recovery drill. Operates only on a disposable, local Compose project."""
import secrets
import subprocess
import time
from uuid import uuid4

from stack import scratch

# The clients run inside the disposable API service, so no ports need publishing.
CLIENT = """
import time
from concurrent.futures import ThreadPoolExecutor
import httpx2

prefix = "http://127.0.0.1:8001/api/v1/"
client = httpx2.Client(base_url=prefix, trust_env=False, timeout=20)
if stage == "submit":
    assert client.post("auth/register", json=account).status_code == 201
login = client.post("auth/login", data={"username": account["email"], "password": account["password"]})
assert login.status_code == 200
client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
if stage == "submit":
    assert client.post("knowledge-bases", json={"name": "Recovery"}).status_code == 201
path = "knowledge-bases/" + client.get("knowledge-bases").json()[0]["id"] + "/documents"

def upload(n):
    data = b"Temporary text for a restart drill. " * 60
    if n == 2:
        data += b"Second task."
    result = client.post(path, params={"background": "true"},
                         files={"file": (str(n) + ".txt", data, "text/plain")})
    return result.status_code

def tasks():
    response = client.get(path)
    assert response.status_code == 200
    rows = response.json()
    assert len(rows) == 2
    return rows

def wait_for(state, count):
    for _ in range(180):
        found = [row for row in tasks() if row["task"] == state]
        if len(found) == count:
            return found
        time.sleep(.5)
    raise RuntimeError("Expected task state " + state)

def change(row, action):
    result = client.post(path + "/" + row["id"] + "/task", params={"action": action})
    assert result.status_code == 200

if stage == "submit":
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(upload, [0, 1])) == [202, 409]
    assert upload(2) == 202
    change(wait_for("retry_wait", 2)[0], "cancel")
    print("Concurrent duplicate rejected. One task cancelled, one pending retry.")
elif stage == "resume":
    change(wait_for("cancelled", 1)[0], "retry")
    print("Cancellation survived API restart. Manual retry submitted.")
else:
    for row in wait_for("completed", 2):
        assert row["indexed_chunks"] == row["chunk_count"] > 2
        assert row["status"] == "ready"
        assert len(client.get(path + "/" + row["id"] + "/chunks").json()) == row["chunk_count"]
    print("Both tasks fully indexed after client exit and API restart.")
client.close()
"""


def main():
    with scratch() as run:
        account = {"email": f"task-{uuid4().hex}@example.com", "password": secrets.token_hex(24)}

        def check(stage):
            script = f"stage = {stage!r}\naccount = {account!r}\n" + CLIENT
            run("exec", "-T", "api", "python", "-B", "-", input=script.encode())

        run("up", "--no-build", "--wait", "--wait-timeout", "240", "api")
        run("stop", "embed")
        check("submit")
        run("stop", "api")
        run("start", "embed")
        run("start", "api")
        for _ in range(60):
            if run("ps", "-q", "--status", "running", "api", stdout=subprocess.PIPE).stdout.strip():
                try:
                    run("exec", "-T", "api", "python", "-c",
                        "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/health/db',timeout=2)",
                        stderr=subprocess.DEVNULL)
                    break
                except subprocess.CalledProcessError:
                    pass
            time.sleep(1)
        else:
            raise RuntimeError("Disposable API did not restart")
        check("resume")
        check("verify")


if __name__ == "__main__":
    main()
