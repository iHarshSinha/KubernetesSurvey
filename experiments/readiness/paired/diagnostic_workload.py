"""Opt-in request timing and resource counters for the paired readiness workload."""

import asyncio
import json
from pathlib import Path
import sys
import threading
import time

import workload as baseline

CPU_STAT = Path("/sys/fs/cgroup/cpu.stat")
TCP_TABLE = Path("/proc/net/tcp")
TCP_STATS = Path("/proc/net/netstat")
COUNTERS = ("usage_usec", "nr_periods", "nr_throttled", "throttled_usec")


def cpu_stat():
    values = dict(line.split() for line in CPU_STAT.read_text().splitlines())
    quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()
    mcpu = None if quota == "max" else round(1000 * int(quota) / int(period))
    return {**{key: int(values[key]) for key in COUNTERS}, "cpu_quota_mcpu": mcpu}


def listen_stats():
    for line in TCP_TABLE.read_text().splitlines()[1:]:
        fields = line.split()
        if fields[2] == "00000000:0000" and fields[3] == "0A" and int(fields[1].split(":")[1], 16) == baseline.WORK_PORT:
            pending = int(fields[4].split(":")[1], 16)
            break
    else:
        raise RuntimeError("Work socket did not appear in /proc/net/tcp")
    extended = [line.split()[1:] for line in TCP_STATS.read_text().splitlines() if line.startswith("TcpExt:")]
    counters = dict(zip(*extended, strict=True))
    return {"accept_queue_depth": pending, "listen_overflows": int(counters["ListenOverflows"]),
            "listen_drops": int(counters["ListenDrops"])}


class DiagnosticServer(baseline.WorkServer):
    def __init__(self, address):
        self.lock = threading.Lock()
        self.active = 0
        self.accepted = {}
        self.connection = threading.local()
        super().__init__(address, DiagnosticHandler)

    def log(self, record):
        with self.lock:
            print(json.dumps(record, separators=(",", ":")), flush=True)

    def get_request(self):
        client, address = super().get_request()
        with self.lock:
            self.accepted[client] = time.monotonic()
        return client, address

    def process_request_thread(self, request, address):
        with self.lock:
            self.connection.accepted = self.accepted.pop(request)
        super().process_request_thread(request, address)

    def sample(self):
        return {
            "event": "sample", "sampled_mono": time.monotonic(), "sampled_wall": time.time(),
            "active_handlers": self.active, **cpu_stat(), **listen_stats(),
        }


class DiagnosticHandler(baseline.WorkHandler):
    def do_GET(self):
        request_id = self.headers.get("X-Request-ID")
        start = time.monotonic()
        cpu_start = time.thread_time()
        with self.server.lock:
            self.server.active += 1
            active = self.server.active
        try:
            super().do_GET()
        finally:
            finish = time.monotonic()
            elapsed_cpu = time.thread_time() - cpu_start
            with self.server.lock:
                self.server.active -= 1
            self.server.log({
                "event": "handler", "request_id": request_id, "accepted": self.server.connection.accepted,
                "handler_started": start, "handler_finished": finish, "handler_cpu_s": elapsed_cpu,
                "active_handlers_at_start": active,
            })


def sample_periodically(server):
    while True:
        time.sleep(1)
        try:
            server.log(server.sample())
        except (OSError, ValueError, KeyError, RuntimeError) as error:
            server.log({"event": "sample_error", "error": str(error)})
            return


def serve():
    with DiagnosticServer(("0.0.0.0", baseline.WORK_PORT)) as server:
        server.log(server.sample())
        threading.Thread(target=sample_periodically, args=(server,), daemon=True).start()
        started = baseline.START_FILE.with_suffix(".tmp")
        started.write_text(str(time.monotonic()))
        started.replace(baseline.START_FILE)
        server.serve_forever()


async def timed_request(due, phase, service_ip):
    loop = asyncio.get_running_loop()
    while (remaining := due - loop.time()) > 0:
        await asyncio.sleep(remaining)
    request_id = f"{phase}:{due.hex()}"
    started = loop.time()
    connected = sent = first_byte = None
    status, pod, writer = "error", None, None
    try:
        async with asyncio.timeout(baseline.REQUEST_TIMEOUT):
            reader, writer = await asyncio.open_connection(service_ip, baseline.WORK_PORT)
            connected = loop.time()
            writer.write(f"GET /work HTTP/1.0\r\nHost: workload\r\nX-Request-ID: {request_id}\r\n\r\n".encode("ascii"))
            await writer.drain()
            sent = loop.time()
            first = await reader.read(1)
            if not first:
                raise ValueError("Empty HTTP response")
            first_byte = loop.time()
            response = first + await reader.read()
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
        "request_id": request_id, "phase": phase, "scheduled": due, "started": started,
        "connected": connected, "sent": sent, "first_byte": first_byte,
        "finished": loop.time(), "status": status, "pod": pod,
    }


if __name__ == "__main__":
    if sys.argv[1] == "work":
        serve()
    else:
        baseline.request = timed_request
        print(json.dumps(asyncio.run(baseline.generate(json.loads(sys.argv[2])))))
