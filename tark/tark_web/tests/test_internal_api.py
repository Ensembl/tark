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

from django.http import JsonResponse
from django.test import RequestFactory, SimpleTestCase, override_settings
from django.urls import path
from rest_framework.response import Response
from rest_framework.views import APIView

from tark.request_deadline import RequestDeadlineExceeded
from tark_web.utils.apiutils import ApiUtils


class EchoApiView(APIView):
    """A DRF view that reports what the inner request looked like."""

    def get(self, request, item=None):
        return Response({
            "item": item,
            "query": request.query_params.dict(),
            "host": request.get_host(),
            "secure": request.is_secure(),
            "next": request.build_absolute_uri("?page=2"),
        })


def plain_view(request):
    return JsonResponse({"path": request.path})


def broken_view(request):
    raise RuntimeError("boom")


def deadline_view(request):
    raise RequestDeadlineExceeded("request deadline passed before running a query")


urlpatterns = [
    path("api/echo/", EchoApiView.as_view()),
    path("api/echo/<str:item>/", EchoApiView.as_view()),
    path("plain/", plain_view),
    path("broken/", broken_view),
    path("slow/", deadline_view),
]


@override_settings(ROOT_URLCONF=__name__, ALLOWED_HOSTS=["tark.example.org"],
                   SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"))
class InternalGetTest(SimpleTestCase):

    def setUp(self):
        self.request = RequestFactory().get(
            "/web/page/", HTTP_HOST="tark.example.org", HTTP_X_FORWARDED_PROTO="https")

    def test_calls_drf_view_in_process_with_query_and_host(self):
        response = ApiUtils.internal_get(
            self.request, "/api/echo/?identifier_field=NC_000013.11:g.32315674G>A&expand=genes")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "item": None,
            "query": {"identifier_field": "NC_000013.11:g.32315674G>A", "expand": "genes"},
            "host": "tark.example.org",
            "secure": True,
            "next": "https://tark.example.org/api/echo/?page=2",
        })

    def test_path_arguments_and_full_url(self):
        response = ApiUtils.internal_get(self.request, "https://elsewhere.example.com/api/echo/ENSP1/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["item"], "ENSP1")

    def test_appends_slash_like_common_middleware(self):
        response = ApiUtils.internal_get(self.request, "/plain")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"path": "/plain/"})

    def test_unknown_path_is_404(self):
        response = ApiUtils.internal_get(self.request, "/api/missing/")

        self.assertEqual(response.status_code, 404)
        with self.assertRaises(ValueError):
            response.json()

    def test_view_exception_is_logged_and_returned_as_500(self):
        with self.assertLogs("tark", level="ERROR") as logs:
            response = ApiUtils.internal_get(self.request, "/broken/")

        self.assertEqual(response.status_code, 500)
        self.assertIn("Internal API call failed: /broken/", logs.output[0])
        self.assertIn("RuntimeError: boom", logs.output[0])

    def test_request_deadline_is_returned_as_503_with_one_line_log(self):
        with self.assertLogs("tark", level="ERROR") as logs:
            response = ApiUtils.internal_get(self.request, "/slow/")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(logs.output, [
            "ERROR:tark:Internal API call took too long (request deadline passed before running a query): /slow/"])

    def test_works_with_drf_request_as_outer_request(self):
        from rest_framework.request import Request

        response = ApiUtils.internal_get(Request(self.request), "/api/echo/?a=1")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["query"], {"a": "1"})
