# Experiment provenance and attribution

## Where the design came from

The two-condition pilot was proposed by the assistant in the project discussion and authorized by the student. It follows the question developed in the [literature synthesis](../../literature-review/synthesis.md). The assistant prepared the protocol and harness and ran the six measured trials on the student's Mac. The measured requests, Kubernetes snapshots and events are local observations. The pilot used a project-written synthetic HTTP endpoint, an open-loop load generator and analysis scripts, with stock Kubernetes HPA, Metrics Server, Minikube, Docker, Python and Matplotlib. No research artifact, paper figure, dataset or reported result was used as input to the pilot. [Protocol](../pilot-protocol.md) · [Runner and data guide](README.md) · [Results](results.md)

Two papers informed the question before the experiment:

- Dashtbani and Tahvildari show that startup, CPU contention and probe behavior affect autoscaling in benchmark microservices. Their main comparison uses a remediated Sock-Shop login path and six autoscalers. Our study uses one synthetic endpoint and varies an application-level readiness delay while keeping the HPA configuration fixed. [Key Considerations, §§III and V–VI](https://arxiv.org/abs/2510.02585v1)
- Ahmad et al. tie the effectiveness of forecast horizons to pod lifecycle timing in their ProSmart HPA experiment on Online Boutique. Their intervention is the predictive controller and its forecast horizon. Our pilot holds the stock CPU controller fixed and varies the time until a replica can serve traffic. [ProSmart HPA, §5.3 and Figs. 8–9](https://researchmgt.monash.edu/ws/portalfiles/portal/726089987/691019775-oa.pdf)

## Similar work located after the pilot

A targeted web search on 6 December 2026 used combinations of “Kubernetes HPA,” “pod readiness delay,” “artificial startup delay,” “burst latency,” and “throughput.” It found related work, so claims of being first to investigate startup delay or to test an HPA with delayed capacity are unsupported.

- Wen Huang's preprint reports an AKS burst experiment with a synthetic inference service and 45-second startup delay. It compares autoscaler behavior in that setting. Our pilot compares two readiness timings under one unchanged CPU-based HPA. [InferScale, §II-B](https://arxiv.org/html/2610.34006v1)
- Jinna and Kondisetty compare model-server configurations from scale-out to SLO-capable serving and vary cold-start duration in a bursty inference trace replay. Their policy comparison uses an inference workload and a latency SLO. Our scripted experiment compares two readiness timings on the same synthetic endpoint after a fixed scale request. The screening log records the journal issue and DOI deposit dates. [Autoscaling Economics, Figs. 4 and 5(a)](https://ijrai.org/index.php/ijrai/article/download/742/688#page=8) · [Screening log](../../literature-review/screening-log.md)

The later focused screening found a close measurement precedent. Zhou et al. track desired replica count, Ready replica count and p99 recovery in their HPA scheduler comparison. Cite that work when discussing those milestones. [Publisher paper, §5.3.2](https://www.mdpi.com/2076-3417/16/5/2481) · [Screening log](../../literature-review/screening-log.md)

The search was targeted and cannot establish uniqueness of the exact protocol. There is no research priority claim in the results report.

## Manuscript treatment

Describe the contribution as a **local illustrative experiment with project-collected data**. Cite the sources that motivated the research question and the closest related work where applicable. Attribute the HPA implementation to Kubernetes and describe the readiness gate as an experimental intervention. Report the tested workload, comparison conditions and the pre-scale readiness instability. Say which parts were prepared with AI assistance in any disclosure required by the institution or venue. A paper should distinguish the student's conceptual and practical contributions from work proposed, written or executed by the assistant.

For manuscript checks, trace prose, figures, data, methods and code to sources or local artifacts. Cite adapted material at the point of use, preserve applicable attribution and licenses, and phrase conclusions independently. Never present a reused experiment or result as original, and reserve novelty claims for a substantiated literature comparison.
