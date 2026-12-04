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

# Gunicorn server hooks that expose Prometheus metrics for all workers.
#
# Each worker writes its metrics to PROMETHEUS_MULTIPROC_DIR. The master process
# aggregates those files and serves them on METRICS_PORT (default 8001). This
# port is separate from the app port so the public ingress never routes to it
# and Django's ALLOWED_HOSTS does not reject Prometheus scraping by pod IP.
#
# When PROMETHEUS_MULTIPROC_DIR is unset (e.g. local Compose), these hooks do
# nothing. Bind address, workers and timeout stay on the command line.

import glob
import os

from prometheus_client import CollectorRegistry, multiprocess, start_http_server
from prometheus_client.core import GaugeMetricFamily

MULTIPROC_DIR = os.environ.get("PROMETHEUS_MULTIPROC_DIR")
METRICS_PORT = int(os.environ.get("METRICS_PORT", "8001"))


class RequestSlotsCollector:
    """
    Exposes how many requests this pod can handle at once (workers x threads),
    so dashboards can draw in-flight requests against the real limit in every
    environment. A plain collector rather than a Gauge: in multiprocess mode a
    Gauge would be written to the shared files and reported twice.
    """

    def __init__(self, slots):
        self.slots = slots

    def collect(self):
        yield GaugeMetricFamily(
            "tark_gunicorn_request_slots",
            "Requests this pod can handle at once (gunicorn workers x threads).",
            value=self.slots,
        )


def on_starting(server):
    if not MULTIPROC_DIR:
        return
    # The directory is an emptyDir that survives container restarts; stale files
    # from a previous master would otherwise be merged into the new totals.
    os.makedirs(MULTIPROC_DIR, exist_ok=True)
    for path in glob.glob(os.path.join(MULTIPROC_DIR, "*.db")):
        os.remove(path)


def when_ready(server):
    if not MULTIPROC_DIR:
        return
    registry = CollectorRegistry()
    multiprocess.MultiProcessCollector(registry)
    # With the sync worker class threads is 1, so this is just the worker count.
    registry.register(RequestSlotsCollector(server.cfg.workers * server.cfg.threads))
    start_http_server(METRICS_PORT, registry=registry)
    server.log.info("Serving Prometheus metrics on port %s", METRICS_PORT)


def child_exit(server, worker):
    if MULTIPROC_DIR:
        # Drops the dead worker from "live" gauges such as requests in progress.
        multiprocess.mark_process_dead(worker.pid)
