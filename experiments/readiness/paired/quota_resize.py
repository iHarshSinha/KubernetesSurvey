"""Run the diagnostic client with a timed, in-place starting-pod quota control."""

import asyncio
import json
import ssl
import sys
import time
from urllib.request import Request, urlopen

import diagnostic_workload
import workload


def resize_pod(namespace, pod, limit_mcpu, token, context):
    url = f"https://kubernetes.default.svc/api/v1/namespaces/{namespace}/pods/{pod}/resize"
    resources = {"limits": {"cpu": f"{limit_mcpu}m"}}
    body = {"spec": {"containers": [{"name": "work", "resources": resources}]}}
    req = Request(url, data=json.dumps(body).encode(), method="PATCH", headers={
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/strategic-merge-patch+json",
    })
    sent = time.monotonic()
    try:
        with urlopen(req, context=context, timeout=5) as response:
            obj = json.load(response)
    except (OSError, ValueError) as error:
        return {"pod": pod, "sent": sent, "received": time.monotonic(), "error": str(error)}
    work = next(container for container in obj["spec"]["containers"] if container["name"] == "work")
    return {
        "pod": pod, "uid": obj["metadata"]["uid"], "limits": work["resources"]["limits"],
        "requests": work["resources"]["requests"], "sent": sent, "received": time.monotonic(),
    }


async def run_with_resize(config):
    workload.request = diagnostic_workload.timed_request
    original_scale = workload.scale_at
    service_account = workload.SERVICE_ACCOUNT
    namespace = (service_account / "namespace").read_text().strip()
    token = (service_account / "token").read_text().strip()
    tls = ssl.create_default_context(cafile=str(service_account / "ca.crt"))
    resize_result = None

    async def scale_then_resize(target, replicas):
        nonlocal resize_result
        scale_result = await original_scale(target, replicas)
        resize_target = target + config["quota_at"] - config["scale_at"]
        loop = asyncio.get_running_loop()
        while (remaining := resize_target - loop.time()) > 0:
            await asyncio.sleep(remaining)
        actions = await asyncio.gather(*(asyncio.to_thread(
            resize_pod, namespace, pod, config["quota_limit_mcpu"], token, tls,
        ) for pod in config["quota_pods"]))
        resize_result = {"target": resize_target, "actions": actions}
        return scale_result

    workload.scale_at = scale_then_resize
    run = await workload.generate(config)
    run["quota_resize"] = resize_result
    return run


if __name__ == "__main__":
    print(json.dumps(asyncio.run(run_with_resize(json.loads(sys.argv[1])))))
