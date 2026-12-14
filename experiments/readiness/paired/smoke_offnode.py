"""Run an off-node smoke test, calibration, or scripted diagnostic trial."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import threading
import time

import run as paired

CONTEXT = "hpa-readiness-offnode"
CALIBRATION_TAIL_SECONDS = 15
QUOTA_AT_SECONDS = 45


def pinned_to(node):
    return {"kubernetes.io/hostname": node["metadata"]["labels"]["kubernetes.io/hostname"]}


def create_smoke_resources(namespace, load_node, work_node, diagnostic_source, replicas, delay, quota_source=None):
    program = "diagnostic_workload.py" if diagnostic_source else "workload.py"
    code_files = {"workload.py": paired.SOURCE}
    if diagnostic_source:
        code_files[program] = diagnostic_source
    if quota_source:
        code_files["quota_resize.py"] = quota_source
    pod_labels = {"app": "paired-work"}
    work = paired.container(
        "work", ["python", f"/code/{program}", "work"], ("250m", "350m"), ("32Mi", "128Mi"),
    )
    health = paired.container(
        "health", ["python", "/code/workload.py", "health"], ("25m", "100m"), ("16Mi", "64Mi"),
        env=[{"name": "READINESS_DELAY", "value": str(delay)}],
        readinessProbe={"httpGet": {"path": "/ready", "port": 8081}, "periodSeconds": 1,
                        "timeoutSeconds": 2, "failureThreshold": 3},
    )
    for container in (work, health):
        container["volumeMounts"].append({"name": "state", "mountPath": "/state"})
    code = {"name": "code", "configMap": {"name": "workload"}}
    paired.apply(
        namespace,
        paired.resource("v1", "ConfigMap", "workload", immutable=True,
                        data=code_files),
        paired.resource("v1", "Service", "work", spec={
            "type": "ClusterIP", "internalTrafficPolicy": "Cluster",
            "selector": pod_labels, "ports": [{"port": 8080}],
        }),
        paired.resource("v1", "ServiceAccount", "load"),
        paired.resource("rbac.authorization.k8s.io/v1", "Role", "scale-work", rules=[
            {"apiGroups": ["apps"], "resources": ["deployments/scale"],
             "resourceNames": ["work"], "verbs": ["patch"]},
        ]),
        paired.resource("rbac.authorization.k8s.io/v1", "RoleBinding", "scale-work",
                        roleRef={"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": "scale-work"},
                        subjects=[{"kind": "ServiceAccount", "name": "load", "namespace": namespace}]),
        paired.resource("v1", "Pod", "load", spec={
            "nodeSelector": pinned_to(load_node), "serviceAccountName": "load",
            "restartPolicy": "Never", "volumes": [code],
            "containers": [paired.container("load", ["sleep", "86400"],
                                            ("300m", "1"), ("64Mi", "512Mi"))],
        }),
        paired.resource("apps/v1", "Deployment", "work", spec={
            "replicas": replicas, "selector": {"matchLabels": pod_labels},
            "template": {"metadata": {"labels": pod_labels}, "spec": {
                "nodeSelector": pinned_to(work_node), "automountServiceAccountToken": False,
                "terminationGracePeriodSeconds": 2,
                "volumes": [code, {"name": "state", "emptyDir": {}}],
                "containers": [work, health],
            }},
        }),
    )
    return program


def work_endpoints(namespace):
    endpoint_slices = paired.read_json(namespace, "get", "endpointslices",
                                       "-l", "kubernetes.io/service-name=work")["items"]
    return {
        endpoint["targetRef"]["name"]: endpoint["nodeName"]
        for endpoint_slice in endpoint_slices
        for endpoint in endpoint_slice.get("endpoints", [])
        if endpoint["conditions"].get("ready")
    }


def wait_for_endpoints(namespace, work_node, expected_count):
    for _ in range(40):
        endpoints = work_endpoints(namespace)
        if len(endpoints) == expected_count and set(endpoints.values()) == {work_node}:
            return endpoints
        time.sleep(0.25)
    raise RuntimeError(f"Expected {expected_count} ready endpoints on {work_node}: {endpoints}")


def validate_diagnostics(output, requests, logs):
    counters = ("usage_usec", "nr_periods", "nr_throttled", "throttled_usec",
                "listen_overflows", "listen_drops")
    handlers = {}
    pod_samples = {}
    for pod, lines in logs.items():
        events = [json.loads(line) for line in lines.splitlines()]
        if any(row["event"] == "sample_error" for row in events):
            raise RuntimeError(f"Counter sampling failed on {pod}.")
        samples = [row for row in events if row["event"] == "sample"]
        if len(samples) < 2:
            raise RuntimeError(f"Too few counter samples on {pod}.")
        if any(a["sampled_mono"] >= b["sampled_mono"]
               or any(a[key] > b[key] for key in counters)
               for a, b in zip(samples, samples[1:])):
            raise RuntimeError(f"Nonmonotonic sample timestamps or counters on {pod}.")
        pod_samples[pod] = {
            "samples": len(samples), "max_observed_accept_queue": max(s["accept_queue_depth"] for s in samples),
            **{f"delta_{key}": samples[-1][key] - samples[0][key] for key in counters},
        }
        for row in events:
            if row["event"] != "handler" or not row["request_id"]:
                continue
            rid = row["request_id"]
            if rid in handlers or not row["accepted"] <= row["handler_started"] <= row["handler_finished"]:
                raise RuntimeError(f"Duplicate ID or invalid server timing on {pod}: {rid}")
            handlers[rid] = (pod, row)

    client = {row["request_id"]: row for row in requests}
    if len(client) != len(requests) or handlers.keys() - client.keys():
        raise RuntimeError("Unexpected or duplicate diagnostic request IDs.")
    completed = [row for row in requests if row["status"] == 200]
    for row in completed:
        match = handlers.get(row["request_id"])
        if not match or match[0] != row["pod"]:
            raise RuntimeError(f"Could not join successful reply {row['request_id']} to its handler.")
        if not row["scheduled"] <= row["started"] <= row["connected"] <= row["sent"] <= row["first_byte"] <= row["finished"]:
            raise RuntimeError(f"Invalid client timing for {row['request_id']}.")
    report = {
        "client_requests": len(requests), "client_http_200": len(completed),
        "matched_http_200": len(completed),
        "non_200_with_handler": sum(row["request_id"] in handlers for row in requests if row["status"] != 200),
        "non_200_without_handler": sum(row["request_id"] not in handlers for row in requests if row["status"] != 200),
        "median_handler_cpu_ms": 1000 * median(row["handler_cpu_s"] for _, row in handlers.values()),
        "pod_samples": pod_samples,
    }
    paired.save(output / "diagnostic-validation.json", report)
    print(json.dumps(report, indent=2))


def verify_replica_states(output, expected_counts, initial_endpoints):
    states = [json.loads(line) for line in (output / "state.jsonl").read_text().splitlines()]
    observed_counts = []
    for state in states:
        if "error" in state:
            raise RuntimeError(f"State collection failed: {state['error']}")
        items = state["items"]
        deployments = [item for item in items if item["kind"] == "Deployment" and item["metadata"]["name"] == "work"]
        if len(deployments) != 1:
            raise RuntimeError("Each state must include the work Deployment.")
        desired = deployments[0]["spec"]["replicas"]
        if not observed_counts or observed_counts[-1] != desired:
            observed_counts.append(desired)
        if any(item["kind"] == "HorizontalPodAutoscaler" for item in items):
            raise RuntimeError("HPA was present in a scripted or fixed-replica trial.")
        ready_endpoints = {
            endpoint["targetRef"]["name"]
            for item in items if item["kind"] == "EndpointSlice"
            and item["metadata"]["labels"].get("kubernetes.io/service-name") == "work"
            for endpoint in item["endpoints"] if endpoint["conditions"].get("ready")
        }
        if not initial_endpoints.keys() <= ready_endpoints:
            raise RuntimeError("An initial ready endpoint was absent during the trace.")
        if any(container.get("restartCount", 0) for pod in items
               if pod["kind"] == "Pod" and pod["metadata"].get("labels", {}).get("app") == "paired-work"
               for container in pod["status"].get("containerStatuses", ())):
            raise RuntimeError("A workload pod restarted during the trace.")
    if observed_counts != expected_counts:
        raise RuntimeError(f"Expected replica counts {expected_counts}, observed {observed_counts}.")
    return len(states)


def calibration_counts(result):
    phase = result["phases"]["burst"]
    tail_start = phase["start"] + phase["seconds"] - CALIBRATION_TAIL_SECONDS
    rows = [row for row in result["requests"] if row["phase"] == "burst"]
    tail = [row for row in rows if row["scheduled"] >= tail_start]
    if len(tail) != CALIBRATION_TAIL_SECONDS * phase["rps"]:
        raise RuntimeError("The final 15 seconds did not contain the expected requests.")

    def count(cohort):
        return {"offered": len(cohort),
                "on_time": sum(r["status"] == 200 and r["finished"] - r["scheduled"] <= paired.DEADLINE
                               for r in cohort)}

    return {"burst": count(rows), "final_15_seconds": count(tail)}


def authorize_starting_pod_resize(namespace, pod_names):
    paired.apply(namespace, paired.resource(
        "rbac.authorization.k8s.io/v1", "Role", "scale-work", rules=[
            {"apiGroups": ["apps"], "resources": ["deployments/scale"],
             "resourceNames": ["work"], "verbs": ["patch"]},
            {"apiGroups": [""], "resources": ["pods/resize"],
             "resourceNames": sorted(pod_names), "verbs": ["patch"]},
        ],
    ))


def validate_quota(run, config, initial_endpoints, pods, logs):
    result = run["quota_resize"]
    requested = config["quota_limit_mcpu"]
    expected_targets = set(initial_endpoints)
    pod_uids = {pod["metadata"]["name"]: pod["metadata"]["uid"] for pod in pods}
    target = run["phases"]["burst"]["start"] + QUOTA_AT_SECONDS
    if abs(result["target"] - target) > 1e-6 or {a["pod"] for a in result["actions"]} != expected_targets:
        raise RuntimeError("Quota intervention target or pod set differed from the protocol.")
    for action in result["actions"]:
        if ("error" in action or action["uid"] != pod_uids[action["pod"]]
                or action["requests"].get("cpu") != "250m"
                or action["limits"].get("cpu") != f"{requested}m"
                or not 0 <= action["sent"] - target <= 0.25
                or not 0 <= action["received"] - action["sent"] <= 2):
            raise RuntimeError(f"Invalid quota action: {action}")
    onset = run["clock"]["wall"] + run["phases"]["burst"]["start"] - run["clock"]["monotonic"]
    effective = {}
    for name, lines in logs.items():
        samples = [event for event in map(json.loads, lines.splitlines()) if event["event"] == "sample"]
        observed = {row["cpu_quota_mcpu"] for row in samples}
        if name in expected_targets and requested != 350:
            first = next(row["sampled_wall"] - onset for row in samples if row["cpu_quota_mcpu"] == requested)
            if observed != {350, requested} or not 44 <= first <= 50:
                raise RuntimeError(f"{name}: quota was not observed in the planned transition interval.")
            effective[name] = first
        elif observed != {350}:
            raise RuntimeError(f"{name}: unexpected effective quota {observed}.")
    return {"requested_mcpu": requested, "actions": result["actions"],
            "first_new_kernel_quota_burst_s": effective}


def main_study_observations(output, initial_endpoints, work_node):
    states = [json.loads(line) for line in (output / "state.jsonl").read_text().splitlines()]
    valid = [state for state in states if "error" not in state]
    if not valid:
        raise RuntimeError("No usable cluster-state snapshots.")
    initial_absences = 0
    restarted = set()
    wrong_nodes = set()
    workload_pods = set()
    desired = set()
    for state in valid:
        items = state["items"]
        if any(obj["kind"] == "HorizontalPodAutoscaler" for obj in items):
            raise RuntimeError("HPA was present in the scripted trial.")
        desired.update(obj["spec"]["replicas"] for obj in items
                       if obj["kind"] == "Deployment" and obj["metadata"]["name"] == "work")
        ready = {ep["targetRef"]["name"] for obj in items if obj["kind"] == "EndpointSlice"
                 and obj["metadata"]["labels"].get("kubernetes.io/service-name") == "work"
                 for ep in obj["endpoints"] if ep["conditions"].get("ready")}
        initial_absences += int(not initial_endpoints.keys() <= ready)
        for obj in items:
            if obj["kind"] != "Pod" or obj["metadata"].get("labels", {}).get("app") != "paired-work":
                continue
            name = obj["metadata"]["name"]
            workload_pods.add(name)
            if obj["spec"].get("nodeName") not in (None, work_node):
                wrong_nodes.add(name)
            if any(c.get("restartCount", 0) for c in obj["status"].get("containerStatuses", ())):
                restarted.add(name)
    if wrong_nodes or desired - {2, 4}:
        raise RuntimeError(f"Unexpected workload placement or replica count: {wrong_nodes}, {desired}")
    return {
        "state_samples": len(valid), "state_errors": len(states) - len(valid),
        "initial_endpoint_absence_samples": initial_absences,
        "restarted_work_pods": sorted(restarted), "observed_work_pods": sorted(workload_pods),
        "sampled_desired_counts": sorted(desired),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--instrument", action="store_true", help="Collect per-request and kernel diagnostics.")
    parser.add_argument("--main-study", action="store_true", help="Apply the frozen scripted main-study validation rules.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fixed-replicas", type=int, choices=(2, 4), help="Use the fixed-replica calibration trace.")
    mode.add_argument("--paired-delay", type=int, choices=(0, 5, 10, 20, 40), help="Run one scripted readiness trial.")
    parser.add_argument("--burst-seconds", type=int, help="Set a scripted trial's burst duration.")
    parser.add_argument("--quota-limit-mcpu", type=int, choices=(350, 700),
                        help="Apply a starting-pod work CPU quota at burst second 45.")
    parser.add_argument("--rate", type=int, default=40, help="Burst request rate (default: 40).")
    parser.add_argument("--load-node", default=CONTEXT)
    parser.add_argument("--work-node", default=f"{CONTEXT}-m02")
    args = parser.parse_args()
    if args.load_node == args.work_node:
        parser.error("The load and workload nodes must differ.")
    if args.rate <= 0:
        parser.error("The burst rate must be positive.")
    if args.burst_seconds is not None and (args.paired_delay is None or args.burst_seconds <= paired.SCALE_AT):
        parser.error("A custom burst requires a scripted trial and must extend past scale-out.")
    if args.quota_limit_mcpu and (not args.instrument or args.paired_delay is None):
        parser.error("A quota trial requires instrumentation and scripted scale-out.")
    if args.main_study and (not args.instrument or args.paired_delay is None or args.quota_limit_mcpu):
        parser.error("The scripted main study uses an instrumented readiness gate, with no quota patch.")

    diagnostic_source = Path(__file__).with_name("diagnostic_workload.py").read_text() if args.instrument else None
    quota_source = Path(__file__).with_name("quota_resize.py").read_text() if args.quota_limit_mcpu else None
    paired.CONTEXT = CONTEXT
    nodes = [paired.read_json("default", "get", "node", name)
             for name in (args.load_node, args.work_node)]
    if not all(any(c["type"] == "Ready" and c["status"] == "True"
                   for c in node["status"]["conditions"]) for node in nodes):
        raise RuntimeError("Both nodes must be Ready.")
    args.output.mkdir(parents=True)
    fixed = args.fixed_replicas is not None
    diagnostic_trial = args.paired_delay is not None
    delay = args.paired_delay if diagnostic_trial else 0
    starting_replicas = args.fixed_replicas if fixed else 2
    target_replicas = starting_replicas if fixed else 4
    label = "cal" if fixed else "pair" if diagnostic_trial else "smoke"
    namespace = f"offnode-{label}-{int(time.time())}"
    warm_seconds = paired.WARM_SECONDS if diagnostic_trial else 12 if fixed else 10
    burst_seconds = paired.BURST_SECONDS if diagnostic_trial else 25 if fixed else 30
    if args.burst_seconds is not None:
        burst_seconds = args.burst_seconds
    scale_at = paired.SCALE_AT if diagnostic_trial else None if fixed else 8
    phases = (("warm", warm_seconds, paired.WARM_RATE),
              ("burst", burst_seconds, args.rate), ("cool", 5, paired.WARM_RATE))
    config = {"phases": phases, "scale_at": scale_at, "target_replicas": target_replicas}
    paired.save(args.output / "config.json", {
        "namespace": namespace, "context": CONTEXT, "load_node": args.load_node,
        "work_node": args.work_node, "workload_sha256": sha256(paired.SOURCE.encode()).hexdigest(),
        "readiness_delay_s": delay, "main_study": args.main_study,
        **config,
    })
    if diagnostic_source:
        (args.output / "diagnostic-source.sha256").write_text(sha256(diagnostic_source.encode()).hexdigest() + "\n")
    paired.kubectl(namespace, "create", "namespace", namespace)
    print(f"Namespace {namespace}: creating load and workload on separate nodes", flush=True)
    program = create_smoke_resources(namespace, *nodes, diagnostic_source, starting_replicas, delay, quota_source)
    paired.kubectl(namespace, "wait", "--for=condition=Ready", "pod/load",
                   "--timeout=180s", timeout=190)
    paired.kubectl(namespace, "rollout", "status", "deployment/work",
                   "--timeout=180s", timeout=190)
    initial_endpoints = wait_for_endpoints(namespace, args.work_node, starting_replicas)
    if quota_source:
        authorize_starting_pod_resize(namespace, initial_endpoints)
        config.update(quota_at=QUOTA_AT_SECONDS, quota_limit_mcpu=args.quota_limit_mcpu,
                      quota_pods=sorted(initial_endpoints))
        saved = json.loads((args.output / "config.json").read_text())
        paired.save(args.output / "config.json", {**saved, **config})
        (args.output / "quota-source.sha256").write_text(sha256(quota_source.encode()).hexdigest() + "\n")
    if args.main_study and paired.read_json(namespace, "get", "hpa")["items"]:
        raise RuntimeError("An HPA was present before the scripted trial.")
    service = paired.read_json(namespace, "get", "service/work")
    address = service["spec"]["clusterIP"]
    dns = paired.kubectl(namespace, "exec", "load", "--", "python", "-c",
                         'import socket; print(socket.gethostbyname("work"))').strip()
    if dns != address:
        raise RuntimeError(f"Load pod resolved {dns}, but the Service ClusterIP is {address}.")
    print(f"Service verified at {address}; starting the request trace", flush=True)
    stop = threading.Event()
    if fixed or diagnostic_trial:
        monitor = threading.Thread(target=paired.monitor, args=(namespace, args.output / "state.jsonl", stop))
        monitor.start()
    try:
        client_command = ["/code/quota_resize.py"] if quota_source else [f"/code/{program}", "load"]
        raw = paired.kubectl(namespace, "exec", "load", "--", "python", *client_command,
                             json.dumps(config), timeout=sum(seconds for _, seconds, _ in phases) + 20)
    finally:
        if fixed or diagnostic_trial:
            stop.set()
            monitor.join()
    (args.output / "requests.json").write_text(raw)
    result = json.loads(raw)
    endpoints = work_endpoints(namespace) if args.main_study else wait_for_endpoints(namespace, args.work_node, target_replicas)
    pods = paired.read_json(namespace, "get", "pods")["items"]
    pod_nodes = {pod["metadata"]["name"]: pod["spec"]["nodeName"] for pod in pods}
    phase_counts = Counter(row["phase"] for row in result["requests"])
    status_counts = Counter(str(row["status"]) for row in result["requests"])
    responders = {row["pod"] for row in result["requests"] if row["status"] == 200}
    lags = sorted(row["started"] - row["scheduled"] for row in result["requests"])
    p99_ms = 1000 * lags[(99 * len(lags) - 1) // 100]
    scale = result["scale"]
    checks = {
        "load_on_designated_node": pod_nodes.get("load") == args.load_node,
        "work_pods_on_designated_node": set(pod_nodes) == {"load", *endpoints}
        and all(pod_nodes[name] == args.work_node for name in endpoints),
        "service_cluster_ip": dns == address,
        "scheduled_request_counts": phase_counts == {name: seconds * rate for name, seconds, rate in phases},
        "warmup_all_on_time": all(row["status"] == 200 and row["finished"] - row["scheduled"] <= paired.DEADLINE
                                 for row in result["requests"] if row["phase"] == "warm"),
        "dispatch_p99_at_most_50_ms": p99_ms <= 50,
        "all_successes_from_service_endpoints": responders <= set(endpoints),
    }
    if args.main_study:
        work_pods = [p for p in pods if p["metadata"].get("labels", {}).get("app") == "paired-work"]
        checks["work_pods_on_designated_node"] = all(p["spec"].get("nodeName") in (None, args.work_node)
                                                     for p in work_pods)
        phase_heads = result["phases"]
        checks["exact_arrival_schedule"] = all(
            head["seconds"] == length and head["rps"] == rate
            and all(abs(row["scheduled"] - (head["start"] + index / rate)) < 1e-6
                    for index, row in enumerate(r for r in result["requests"] if r["phase"] == name))
            for name, length, rate in phases for head in [phase_heads[name]]
        )
    if fixed:
        checks["fixed_replicas"] = scale is None and endpoints == initial_endpoints
    else:
        checks["scale_request_acknowledged"] = scale.get("replicas") == target_replicas
        if diagnostic_trial:
            expected = result["phases"]["burst"]["start"] + scale_at
            checks["scale_patch_timing"] = (
                abs(scale["target"] - expected) < 1e-6
                and abs(scale["sent"] - expected) <= 0.25
                and 0 <= scale["received"] - scale["sent"] <= 1.0
            )
        checks["new_endpoint_returned_a_success"] = bool(responders - set(initial_endpoints))
    report = {
        "namespace": namespace, "pod_nodes": pod_nodes, "service_cluster_ip": address,
        "dns_from_load": dns, "initial_ready_endpoints": initial_endpoints,
        "final_ready_endpoints": endpoints, "responding_pods": sorted(pod for pod in responders if pod),
        "phase_counts": phase_counts, "status_counts": status_counts,
        "dispatch_p99_ms": p99_ms, "scale": scale, "checks": checks,
    }
    if fixed:
        report["calibration"] = calibration_counts(result)
    if args.main_study:
        for key in ("warmup_all_on_time", "all_successes_from_service_endpoints", "new_endpoint_returned_a_success"):
            report.setdefault("observations", {})[key] = checks.pop(key)
        report["observations"].update(main_study_observations(args.output, initial_endpoints, args.work_node))
    paired.save(args.output / "validation.json", report)
    print(json.dumps(report, indent=2))
    if diagnostic_source:
        names = ({p["metadata"]["name"] for p in work_pods} if args.main_study else set(endpoints))
        logs = {}
        missing = {}
        for name in sorted(names):
            try:
                logs[name] = paired.kubectl(namespace, "logs", name, "-c", "work")
            except RuntimeError as error:
                if not args.main_study:
                    raise
                missing[name] = str(error)
        paired.save(args.output / "work-diagnostics.json", logs)
        try:
            validate_diagnostics(args.output, result["requests"], logs)
        except (RuntimeError, ValueError) as error:
            if not args.main_study:
                raise
            report["diagnostic_limit"] = str(error)
        if missing:
            report["missing_work_logs"] = missing
        if quota_source:
            report["quota"] = validate_quota(result, config, initial_endpoints, pods, logs)
        if args.main_study:
            paired.save(args.output / "validation.json", report)
    if not all(checks.values()):
        raise RuntimeError("One or more off-node checks failed.")
    if (fixed or diagnostic_trial) and not args.main_study:
        counts = [starting_replicas] if fixed else [starting_replicas, target_replicas]
        state_count = verify_replica_states(args.output, counts, initial_endpoints)
        if fixed:
            report["calibration"]["state_samples"] = state_count
        else:
            report["state_samples"] = state_count
        paired.save(args.output / "validation.json", report)


if __name__ == "__main__":
    main()
