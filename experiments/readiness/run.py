"""Run the readiness pilot in a dedicated, preconfigured Kubernetes context."""

import argparse
import hashlib
import json
import subprocess
import threading
import time
from pathlib import Path

CONTEXT = "hpa-readiness"
NAMESPACE = "hpa-study"
IMAGE = "python:3.12-slim"
HERE = Path(__file__).resolve().parent
WORKLOAD_SOURCE = (HERE / "workload.py").read_text()
WORKLOAD_HASH = hashlib.sha256(WORKLOAD_SOURCE.encode()).hexdigest()
WORKLOAD_CONFIG = f"workload-{WORKLOAD_HASH[:12]}"


def kubectl(*args, **kwargs):
    return subprocess.run(
        ["kubectl", "--context", CONTEXT, "-n", NAMESPACE, *args],
        check=True, text=True, capture_output=True, timeout=kwargs.pop("timeout", 35), **kwargs,
    ).stdout


def apply(kind, name, spec, *, api="v1"):
    doc = {"apiVersion": api, "kind": kind, "metadata": {"name": name}, **spec}
    kubectl("apply", "-f", "-", input=json.dumps(doc))


def setup():
    apply("Namespace", NAMESPACE, {})
    apply("ConfigMap", WORKLOAD_CONFIG, {
        "immutable": True, "data": {"workload.py": WORKLOAD_SOURCE},
    })
    apply("Service", "readiness-app", {"spec": {
        "selector": {"app": "readiness-app"}, "ports": [{"port": 8080}],
    }})
    existing = kubectl("get", "pod/load", "--ignore-not-found", "-o", "json")
    if existing and json.loads(existing)["spec"]["volumes"][0]["configMap"]["name"] != WORKLOAD_CONFIG:
        kubectl("delete", "pod/load", "--timeout=60s", timeout=70)
    apply("Pod", "load", {"spec": {
        "restartPolicy": "Never",
        "containers": [{
            "name": "load", "image": IMAGE, "command": ["sleep", "86400"],
            "volumeMounts": [{"name": "code", "mountPath": "/code"}],
            "resources": {"requests": {"cpu": "300m", "memory": "64Mi"}, "limits": {"memory": "512Mi"}},
        }],
        "volumes": [{"name": "code", "configMap": {"name": WORKLOAD_CONFIG}}],
    }})
    kubectl("wait", "--for=condition=Ready", "pod/load", "--timeout=180s", timeout=190)


def deploy(delay):
    labels = {"app": "readiness-app"}
    apply("Deployment", "readiness-app", {"spec": {
        "replicas": 2, "selector": {"matchLabels": labels},
        "template": {"metadata": {"labels": labels}, "spec": {
            "containers": [{
                "name": "app", "image": IMAGE, "command": ["python", "/code/workload.py", "serve"],
                "env": [{"name": "READINESS_DELAY", "value": str(delay)}],
                "ports": [{"containerPort": 8080}],
                "readinessProbe": {"httpGet": {"path": "/ready", "port": 8080}, "periodSeconds": 1, "timeoutSeconds": 5},
                "volumeMounts": [{"name": "code", "mountPath": "/code"}],
                "resources": {"requests": {"cpu": "250m", "memory": "32Mi"},
                              "limits": {"cpu": "350m", "memory": "128Mi"}},
            }],
            "volumes": [{"name": "code", "configMap": {"name": WORKLOAD_CONFIG}}],
        }},
    }}, api="apps/v1")
    kubectl("rollout", "status", "deployment/readiness-app", "--timeout=180s", timeout=190)
    apply("HorizontalPodAutoscaler", "readiness-app", {"spec": {
        "scaleTargetRef": {"apiVersion": "apps/v1", "kind": "Deployment", "name": "readiness-app"},
        "minReplicas": 2, "maxReplicas": 8,
        "metrics": [{"type": "Resource", "resource": {
            "name": "cpu", "target": {"type": "Utilization", "averageUtilization": 65},
        }}],
    }}, api="autoscaling/v2")


def observe(path, stop):
    with path.open("w") as stream:
        while not stop.is_set():
            result = {"at": time.time()}
            try:
                snapshot = json.loads(kubectl(
                    "get", "hpa,deploy,pods,endpointslices", "-o", "json"
                ))
                result["items"] = snapshot["items"]
            except (subprocess.SubprocessError, ValueError) as error:
                result["error"] = str(error)
            print(json.dumps(result), file=stream, flush=True)
            stop.wait(2)


def trial(folder, label, delay):
    path = folder / label
    path.mkdir()
    kubectl("delete", "hpa/readiness-app", "deployment/readiness-app", "--ignore-not-found",
            "--cascade=foreground", "--timeout=60s", timeout=70)
    deploy(delay)
    stop = threading.Event()
    thread = threading.Thread(target=observe, args=(path / "kubernetes.jsonl", stop))
    thread.start()
    print(f"{label} started", flush=True)
    try:
        data = json.loads(kubectl("exec", "load", "--", "python", "/code/workload.py", "load",
                                  timeout=235))
        data["readiness_delay"] = delay
        data["workload_sha256"] = WORKLOAD_HASH
        (path / "requests.json").write_text(json.dumps(data))
        (path / "events.json").write_text(kubectl("get", "events", "-o", "json"))
    finally:
        stop.set()
        thread.join()
    print(f"{label} recorded {len(data['requests'])} requests", flush=True)


def record_environment(output):
    metrics = json.loads(kubectl("get", "deployment/metrics-server", "-n", "kube-system", "-o", "json"))
    pods = json.loads(kubectl("get", "pod/load", "-o", "json"))
    data = {
        "kubernetes": json.loads(kubectl("version", "-o", "json")),
        "nodes": [
            {"capacity": node["status"]["capacity"], "allocatable": node["status"]["allocatable"],
             "nodeInfo": node["status"]["nodeInfo"]}
            for node in json.loads(kubectl("get", "nodes", "-o", "json"))["items"]
        ],
        "metrics_server_args": metrics["spec"]["template"]["spec"]["containers"][0]["args"],
        "metrics_api_node_sample": json.loads(kubectl("get", "--raw", "/apis/metrics.k8s.io/v1beta1/nodes")),
        "load_image": pods["status"]["containerStatuses"][0]["imageID"],
        "sha256": {name: hashlib.sha256((HERE / name).read_bytes()).hexdigest()
                   for name in ("run.py", "workload.py", "analyze.py")},
    }
    (output / "environment.json").write_text(json.dumps(data, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("smoke", "experiment"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--replacement", choices=("control", "delay"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    setup()
    metadata_folder = args.output
    if args.replacement:
        metadata_folder = args.output / f"replacement-environment-{int(time.time())}"
        metadata_folder.mkdir()
    record_environment(metadata_folder)
    schedule = [("smoke-control", 0), ("smoke-delay", 20)] if args.mode == "smoke" else [
        ("01-control", 0), ("01-delay", 20), ("02-delay", 20), ("02-control", 0),
        ("03-control", 0), ("03-delay", 20),
    ]
    if args.replacement:
        delay = 20 if args.replacement == "delay" else 0
        stamp = int(time.time())
        schedule = [(f"replacement-{args.replacement}-{stamp}", delay)]
    for label, delay in schedule:
        trial(args.output, label, delay)


if __name__ == "__main__":
    main()
