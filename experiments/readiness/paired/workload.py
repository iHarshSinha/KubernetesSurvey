"""Work server, independent probe server and open-loop load process."""

import asyncio
import hashlib
import json
import os
from pathlib import Path
import socket
import ssl
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from urllib.request import Request, urlopen

WORK_SECONDS = 0.020
REQUEST_TIMEOUT = 4
WORK_PORT = 8080
HEALTH_PORT = 8081
START_FILE = Path("/state/started")
SERVICE_ACCOUNT = Path("/var/run/secrets/kubernetes.io/serviceaccount")


class WorkServer(ThreadingHTTPServer):
    request_queue_size = 256


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, pod=None):
        self.send_response_only(status)
        if pod:
            self.send_header("X-Pod", pod)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_args):
        pass


class WorkHandler(Handler):
    def do_GET(self):
        if self.path != "/work":
            self.reply(404)
            return
        deadline = time.thread_time() + WORK_SECONDS
        while time.thread_time() < deadline:
            hashlib.pbkdf2_hmac("sha256", b"request", b"work", 500)
        try:
            self.reply(200, socket.gethostname())
        except (BrokenPipeError, ConnectionResetError):
            pass


class ReadinessHandler(Handler):
    def do_GET(self):
        try:
            ready = time.monotonic() >= float(START_FILE.read_text()) + self.server.delay
        except (OSError, ValueError):
            ready = False
        self.reply(200 if self.path == "/ready" and ready else 503)


async def request(due, phase, service_ip):
    loop = asyncio.get_running_loop()
    await asyncio.sleep(max(0, due - loop.time()))
    started = loop.time()
    status = "error"
    pod = None
    writer = None
    try:
        async with asyncio.timeout(REQUEST_TIMEOUT):
            reader, writer = await asyncio.open_connection(service_ip, WORK_PORT)
            writer.write(b"GET /work HTTP/1.0\r\nHost: workload\r\n\r\n")
            await writer.drain()
            response = await reader.read()
            headers = response.decode("ascii").splitlines()
            status = int(headers[0].split()[1])
            pod = next((line[7:] for line in headers if line.startswith("X-Pod: ")), None)
    except TimeoutError:
        status = "timeout"
    except (OSError, IndexError, ValueError):
        pass
    finally:
        if writer:
            writer.close()
    return {
        "phase": phase, "scheduled": due, "started": started,
        "finished": loop.time(), "status": status, "pod": pod,
    }


def scale(target, replicas):
    namespace = (SERVICE_ACCOUNT / "namespace").read_text().strip()
    token = (SERVICE_ACCOUNT / "token").read_text().strip()
    tls = ssl.create_default_context(cafile=str(SERVICE_ACCOUNT / "ca.crt"))
    req = Request(
        f"https://kubernetes.default.svc/apis/apps/v1/namespaces/{namespace}/deployments/work/scale",
        data=json.dumps({"spec": {"replicas": replicas}}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/merge-patch+json"},
        method="PATCH",
    )
    sent = time.monotonic()
    try:
        with urlopen(req, context=tls, timeout=6) as response:
            obj = json.load(response)
    except (OSError, ValueError) as error:
        return {"target": target, "sent": sent, "received": time.monotonic(), "error": str(error)}
    return {
        "target": target, "sent": sent, "received": time.monotonic(),
        "replicas": obj["spec"]["replicas"], "resource_version": obj["metadata"]["resourceVersion"],
    }


async def scale_at(target, replicas):
    await asyncio.sleep(max(0, target - asyncio.get_running_loop().time()))
    return await asyncio.to_thread(scale, target, replicas)


async def generate(config):
    loop = asyncio.get_running_loop()
    service_ip = socket.gethostbyname("work")
    clock = {"wall": time.time(), "monotonic": loop.time()}
    start = loop.time() + 1
    phases = {}
    tasks = []
    for phase, seconds, rps in config["phases"]:
        phases[phase] = {"start": start, "seconds": seconds, "rps": rps}
        tasks.extend(asyncio.create_task(request(start + index / rps, phase, service_ip))
                     for index in range(seconds * rps))
        start += seconds
    scale_task = None
    if config["scale_at"] is not None:
        target = phases["burst"]["start"] + config["scale_at"]
        scale_task = asyncio.create_task(scale_at(target, config["target_replicas"]))
    rows = await asyncio.gather(*tasks)
    return {"clock": clock, "phases": phases, "requests": rows,
            "scale": await scale_task if scale_task else None}


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "work":
        with WorkServer(("0.0.0.0", WORK_PORT), WorkHandler) as server:
            marker = START_FILE.with_suffix(".tmp")
            marker.write_text(str(time.monotonic()))
            marker.replace(START_FILE)
            print(json.dumps({"started": float(START_FILE.read_text()),
                              "listen_backlog": server.request_queue_size,
                              "kernel_somaxconn": int(Path("/proc/sys/net/core/somaxconn").read_text())}), flush=True)
            server.serve_forever()
    elif mode == "health":
        with HTTPServer(("0.0.0.0", HEALTH_PORT), ReadinessHandler) as server:
            server.delay = int(os.environ["READINESS_DELAY"])
            server.serve_forever()
    else:
        print(json.dumps(asyncio.run(generate(json.loads(sys.argv[2])))))
