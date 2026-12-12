"""HTTP workload and in-cluster open-loop generator for the readiness pilot."""

import asyncio
import hashlib
import json
import os
import socket
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

WORK_SECONDS = 0.020
REQUEST_TIMEOUT = 4
PHASES = (("warm", 40, 10), ("burst", 120, 65), ("cool", 35, 10))
SERVICE = "readiness-app"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        ready = time.monotonic() >= self.server.ready_at
        if self.path == "/ready":
            self.send_response_only(200 if ready else 503)
        elif self.path == "/work" and ready:
            deadline = time.thread_time() + WORK_SECONDS
            while time.thread_time() < deadline:
                hashlib.pbkdf2_hmac("sha256", b"request", b"work", 500)
            self.send_response_only(200)
            self.send_header("X-Pod", socket.gethostname())
        else:
            self.send_response_only(503)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_args):
        pass


async def request(due, phase, epoch_offset, service_ip):
    loop = asyncio.get_running_loop()
    await asyncio.sleep(max(0, due - loop.time()))
    started = loop.time()
    status = "error"
    pod = None
    writer = None
    try:
        async with asyncio.timeout(REQUEST_TIMEOUT):
            reader, writer = await asyncio.open_connection(service_ip, 8080)
            writer.write(b"GET /work HTTP/1.0\r\nHost: readiness-app\r\n\r\n")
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
    finished = loop.time()
    return {
        "phase": phase,
        "scheduled": due + epoch_offset,
        "started": started + epoch_offset,
        "seconds": finished - started,
        "status": status,
        "pod": pod,
    }


async def generate():
    loop = asyncio.get_running_loop()
    offset = time.time() - loop.time()
    service_ip = socket.gethostbyname(SERVICE)
    phase_start = loop.time() + 1
    tasks = []
    boundaries = {}
    for phase, duration, rate in PHASES:
        boundaries[phase] = {"start": phase_start + offset, "seconds": duration, "rps": rate}
        for i in range(duration * rate):
            due = phase_start + i / rate
            tasks.append(asyncio.create_task(request(due, phase, offset, service_ip)))
        phase_start += duration
    return {"phases": boundaries, "requests": await asyncio.gather(*tasks)}


if __name__ == "__main__":
    if sys.argv[1] == "serve":
        server = ThreadingHTTPServer(("0.0.0.0", 8080), Handler)
        server.request_queue_size = 256
        server.ready_at = time.monotonic() + float(os.environ["READINESS_DELAY"])
        server.serve_forever()
    else:
        print(json.dumps(asyncio.run(generate())))
