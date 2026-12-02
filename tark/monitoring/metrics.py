"""
.. See the NOTICE file distributed with this work for additional information
   regarding copyright ownership.

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at

       http://www.apache.org/licenses/LICENSE-2.0

   Unless required by applicable law or agreed to in writing, software
   distributed under the License is distributed on an "AS IS" BASIS,
   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
   See the License for the specific language governing permissions and
   limitations under the License.
"""

# Prometheus metric definitions for Tark.
#
# Gunicorn runs several worker processes, so in Kubernetes these metrics are
# written to PROMETHEUS_MULTIPROC_DIR and served, aggregated, by the gunicorn
# master on a separate port (see gunicorn.conf.py at the repository root).
# Without that variable they live in the default in-process registry.
#
# This deliberately uses prometheus-client directly rather than django-prometheus:
# as of Dec 2026 its latest stable release (2.5.0) requires Django<6.1.

from prometheus_client import Counter, Gauge, Histogram

# Tark has slow search and alignment endpoints and gunicorn allows up to 300s.
HTTP_LATENCY_BUCKETS = (
    0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0,
)
DB_LATENCY_BUCKETS = (
    0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 5.0, 10.0, 30.0, 60.0,
)

HTTP_REQUESTS = Counter(
    "tark_http_requests",
    "HTTP responses by view, method and status code.",
    ["view", "method", "status"],
)

HTTP_REQUEST_DURATION = Histogram(
    "tark_http_request_duration_seconds",
    "Time spent producing a response, including all middleware.",
    ["view", "method"],
    buckets=HTTP_LATENCY_BUCKETS,
)

HTTP_REQUESTS_IN_PROGRESS = Gauge(
    "tark_http_requests_in_progress",
    "Requests currently being handled, summed over live gunicorn workers.",
    multiprocess_mode="livesum",
)

HTTP_EXCEPTIONS = Counter(
    "tark_http_exceptions",
    "Unhandled exceptions raised by views, by exception type.",
    ["view", "type"],
)

DB_QUERY_DURATION = Histogram(
    "tark_db_query_duration_seconds",
    "Time spent executing database queries, by database alias.",
    ["alias"],
    buckets=DB_LATENCY_BUCKETS,
)

DB_ERRORS = Counter(
    "tark_db_errors",
    "Database queries that raised an exception, by alias and exception type.",
    ["alias", "type"],
)
