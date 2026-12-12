| Trial | Desired | HPA status | HPA poll | Container start | Pod Ready | Endpoint poll | First new reply | Reply from endpoint pod |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 01-control | 4 | 32.99 | 35.34 | 33.99 | 33.99 | 35.34 | 35.25 | same pod |
| 01-delay | 4 | 78.56 | 80.81 | 78.56 | 99.56 | 101.50 | 100.20 | 101.28 |
| 02-delay | 4 | 33.04 | 35.37 | 34.04 | 55.04 | 56.08 | 55.28 | same pod |
| 02-control | 3 | 18.41 | 20.93 | 18.41 | 19.41 | 20.93 | 20.50 | same pod |
| 03-control | 4 | 33.81 | 35.46 | 33.81 | 34.81 | 35.46 | 35.47 | 35.58 |
| 03-delay | 3 | 18.29 | 20.94 | 19.29 | 39.29 | 41.67 | 40.22 | same pod |

| Trial | Warm timeouts | Burst HTTP 200 | Burst timeouts | Original pod unready poll | Original recovery | Aligned p99 + success | On-time success |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 01-control | 0 | 6121 | 1679 | — | — | — | 90 |
| 01-delay | 0 | 3053 | 4747 | 31.24 | — | — | — |
| 02-delay | 14 | 4525 | 3275 | — | — | — | — |
| 02-control | 7 | 6267 | 1533 | — | 90 | 90 | 90 |
| 03-control | 0 | 5881 | 1919 | — | 100 | 100 | 100 |
| 03-delay | 3 | 5541 | 2259 | — | 120 | 120 | 115 |

| Trial | Original pod | First recorded probe header timeout |
| --- | --- | --- |
| 01-control | readiness-app-7fdcbdf546-mxbrl | 5.99 |
| 01-control | readiness-app-7fdcbdf546-jfwmk | 10.99 |
| 01-delay | readiness-app-76c55c554-zhsl6 | 14.56 |
| 01-delay | readiness-app-76c55c554-g7pxd | 21.56 |
| 02-delay | readiness-app-76c55c554-q45s6 | 8.04 |
| 02-delay | readiness-app-76c55c554-q546m | 11.04 |
| 02-control | readiness-app-7fdcbdf546-wb9pk | 10.41 |
| 02-control | readiness-app-7fdcbdf546-gzwsl | 11.41 |
| 03-control | readiness-app-7fdcbdf546-9kp28 | 9.81 |
| 03-control | readiness-app-7fdcbdf546-xphc7 | 11.81 |
| 03-delay | readiness-app-76c55c554-5vjzx | 10.29 |
| 03-delay | readiness-app-76c55c554-c7wvq | 12.29 |

