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

import time

from django.conf import settings

from monitoring.metrics import (
    HTTP_EXCEPTIONS,
    HTTP_REQUEST_DURATION,
    HTTP_REQUESTS,
    HTTP_REQUESTS_IN_PROGRESS,
)

# Anything else is collapsed into "other" so junk methods cannot create new series.
KNOWN_METHODS = frozenset(
    ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
)


def view_label(request):
    """
    A bounded label for the view that handled the request: the URL name, or the
    dotted path of the view when the pattern is unnamed. Never the raw path,
    which would create one series per gene/transcript ID.
    """
    match = getattr(request, "resolver_match", None)
    if match is not None:
        return match.view_name
    if settings.STATIC_URL and request.path_info.startswith(settings.STATIC_URL):
        return "static"
    return "<unresolved>"


def method_label(request):
    return request.method if request.method in KNOWN_METHODS else "other"


class PrometheusMiddleware:
    """
    Records request count, latency and in-flight requests. Place it first in
    MIDDLEWARE so the timing covers every other middleware.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        start = time.perf_counter()
        with HTTP_REQUESTS_IN_PROGRESS.track_inprogress():
            response = self.get_response(request)
        duration = time.perf_counter() - start

        view = view_label(request)
        method = method_label(request)
        HTTP_REQUESTS.labels(view, method, str(response.status_code)).inc()
        HTTP_REQUEST_DURATION.labels(view, method).observe(duration)
        return response

    def process_exception(self, request, exception):
        HTTP_EXCEPTIONS.labels(view_label(request), type(exception).__name__).inc()
        # Let Django's normal exception handling produce the response.
        return None
