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

import io
import json
import logging
from urllib.parse import urlsplit

from django.core.handlers.wsgi import WSGIRequest
from django.urls import Resolver404, resolve

from tark.request_deadline import RequestDeadlineExceeded

logger = logging.getLogger("tark")

# Headers copied from the outer request so the inner one has the same host and
# scheme (ALLOWED_HOSTS, SECURE_PROXY_SSL_HEADER and absolute URLs in
# pagination links all depend on them).
FORWARDED_META_KEYS = (
    "HTTP_HOST",
    "HTTP_X_FORWARDED_PROTO",
    "HTTP_X_FORWARDED_HOST",
    "HTTP_X_FORWARDED_PORT",
    "HTTP_X_FORWARDED_FOR",
    "REMOTE_ADDR",
)


class InternalApiResponse(object):
    """
    The subset of requests.Response that callers of ApiUtils.internal_get use:
    status_code, content, text and json().
    """

    def __init__(self, status_code, content=b""):
        self.status_code = status_code
        self.content = content

    @property
    def text(self):
        return self.content.decode("utf-8", errors="replace")

    def json(self):
        return json.loads(self.content)


class ApiUtils(object):

    @classmethod
    def get_host_url(cls, request):
        hostname = request.get_host()
        http_protocal = 'https' if request.is_secure() else 'http'
        host_url = http_protocal + '://' + hostname
        return host_url

    @classmethod
    def internal_get(cls, request, url):
        """
        Call one of Tark's own GET endpoints in-process and return its response.

        This replaces requests.get(host_url + url). Going over HTTP made every
        web page hold one gunicorn worker while waiting for a second one to
        serve the API call, and routed that call out through the public
        front-end and back. Under load all workers ended up waiting on each
        other. Here the URL is resolved and the view is called directly in the
        same worker, so filters, ?expand handling, pagination and serializers
        behave exactly as they do over HTTP.

        `url` may be a path ("/api/transcript/?stable_id=...") or a full URL;
        any scheme and host are ignored. Middleware does not run for the inner
        call, but the outer request's deadline still applies to its queries.
        Failures are returned as a 404, 500 or (deadline) 503 status, as over
        HTTP, rather than raised.
        """
        parts = urlsplit(url)
        path = parts.path or "/"

        environ = {
            "REQUEST_METHOD": "GET",
            "SCRIPT_NAME": "",
            "PATH_INFO": path,
            "QUERY_STRING": parts.query,
            "SERVER_NAME": request.META.get("SERVER_NAME", "localhost"),
            "SERVER_PORT": request.META.get("SERVER_PORT", "80"),
            "SERVER_PROTOCOL": "HTTP/1.1",
            "HTTP_ACCEPT": "application/json",
            "wsgi.input": io.BytesIO(b""),
            "wsgi.url_scheme": request.META.get("wsgi.url_scheme", "http"),
        }
        for key in FORWARDED_META_KEYS:
            if key in request.META:
                environ[key] = request.META[key]

        try:
            match = resolve(path)
        except Resolver404:
            # Mirror CommonMiddleware's APPEND_SLASH redirect, which
            # requests used to follow.
            if path.endswith("/"):
                return InternalApiResponse(404)
            path = path + "/"
            environ["PATH_INFO"] = path
            try:
                match = resolve(path)
            except Resolver404:
                return InternalApiResponse(404)

        try:
            response = match.func(WSGIRequest(environ), *match.args, **match.kwargs)
            if callable(getattr(response, "render", None)):
                response.render()
        except RequestDeadlineExceeded:
            # The outer request's time budget ran out (see tark/request_deadline.py).
            logger.error("Internal API call stopped at the request deadline: %s", url)
            return InternalApiResponse(503)
        except Exception:
            logger.exception("Internal API call failed: %s", url)
            return InternalApiResponse(500)

        return InternalApiResponse(response.status_code, response.content)

    @classmethod
    def get_feature_diff_url(cls, request, feature_type, diff_form_data):

        host_url = cls.get_host_url(request)
        query_url = "/api/" + feature_type + "/diff/?"
        query_param = None

        for (key, value) in diff_form_data.items():
            if query_param is None:
                query_param = key + "=" + value
            else:
                query_param = query_param + "&" + key + "=" + value

        query_param = query_param + "&expand_all=true"
        feature_diff_url = host_url + query_url + query_param
        return feature_diff_url

    @classmethod
    def get_feature_url(cls, request, feature_type, diff_type, diff_params):

        host_url = cls.get_host_url(request)
        query_url = "/api/" + feature_type + "/?"

        query_param = "stable_id=" + diff_params[diff_type + '_stable_id'] + "&assembly_name=" + \
                      diff_params[diff_type + '_assembly'] + "&release_short_name=" + diff_params[
                          diff_type + '_release'] + \
                      "&expand_all=true"

        return host_url + query_url + query_param

    @classmethod
    def get_release_set_url(cls, request):

        host_url = cls.get_host_url(request)
        query_url = "/api/release/nopagination"
        return host_url + query_url
