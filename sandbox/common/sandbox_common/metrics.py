from prometheus_client import Counter, Gauge, Histogram

LATENCY_BUCKETS = (0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 3.0, 5.0, 10.0)

# The `service` label is added by Prometheus at scrape time (infra/prometheus/prometheus.yml),
# so the app doesn't repeat it. `route` is the route template (/orders/{order_id}),
# never the raw path, to keep label cardinality low.
http_requests_total = Counter(
    "http_requests_total",
    "HTTP requests handled",
    ["method", "route", "status"],
)
http_request_duration_seconds = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency",
    ["method", "route"],
    buckets=LATENCY_BUCKETS,
)

downstream_requests_total = Counter(
    "downstream_requests_total",
    "Calls to other services",
    ["target", "outcome"],
)
downstream_request_duration_seconds = Histogram(
    "downstream_request_duration_seconds",
    "Latency of calls to other services",
    ["target"],
    buckets=LATENCY_BUCKETS,
)

build_info = Gauge("build_info", "Currently running version (value is always 1)", ["version"])
