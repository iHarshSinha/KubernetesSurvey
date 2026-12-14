# Off-node load generator smoke test

Completed December 14, 2026. A new Minikube profile, `hpa-readiness-offnode`, runs Kubernetes v1.37.0 on Docker Desktop. Docker limits each Kubernetes node container to 4 CPUs and 3 GiB of RAM. The load pod is on the control-plane node and all work pods are on the worker node. The two Kubernetes nodes share the same Docker Desktop VM and physical Mac. This setup separates pod placement but retains shared host resources.

The smoke runner reused the byte-identical archived work server, health server, and open-loop request generator. It ran with normal readiness and no HPA. The schedule was 10 seconds at 10 requests/s, 30 seconds at 40 requests/s, and 5 seconds at 10 requests/s. The load pod requested a scripted scale from two to four replicas at burst second 8.

## Checks

| Check | Observed result |
| --- | --- |
| Kubernetes placement | Load pod on `hpa-readiness-offnode`; all work pods on `hpa-readiness-offnode-m02` |
| ClusterIP routing | `work` resolved inside the load pod to the Service ClusterIP `10.96.140.96`; all successful responses identified pods listed on the worker's Service endpoints |
| Scheduled arrivals | All 1,350 recorded at the planned spacing, including 1,200 burst arrivals |
| Warm-up | 100 of 100 met the 250 ms deadline |
| Load-generator dispatch | p99 lag was 4.23 ms, within the 50 ms harness limit |
| Scripted scale | API acknowledged four replicas; both added pods returned HTTP 200 via the Service |
| Burst outcomes | 1,154 HTTP 200 replies and 46 client timeouts among the 1,200 burst arrivals |

The smoke establishes placement, traffic routing and scale-path functionality. It used one readiness condition and a short burst. The burst outcomes are not results for the new paired experiment, and this step does not calibrate the workload.

The [run configuration](runs/offnode-smoke-01/config.json), [request log](runs/offnode-smoke-01/requests.json), and [validation record](runs/offnode-smoke-01/validation.json) are saved locally. The [smoke runner](smoke_offnode.py) uses an isolated, newly named namespace per invocation. To repeat on the existing profile, give it a new output directory:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 experiments/readiness/paired/smoke_offnode.py /tmp/offnode-smoke-repeat
```

The profile remains running for the instrumentation step.

The historical run paths in this note refer to the files inside the [off-node trace archives](../offnode-archives/README.md).
