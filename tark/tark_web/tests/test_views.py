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

from unittest import mock

import requests
from django.test import RequestFactory, SimpleTestCase

from tark_web import views


def fake_response(status_code, json_data=None, text=""):
    response = mock.Mock(status_code=status_code, text=text)
    response.json.return_value = json_data
    return response


@mock.patch("tark_web.views.render", side_effect=lambda request, template, context=None: (template, context))
@mock.patch("tark_web.views.requests.get")
class SearchLinkTest(SimpleTestCase):

    def setUp(self):
        self.request = RequestFactory().get("/web/search_link/ENSG00000140943")

    def test_success_renders_results(self, mock_get, mock_render):
        mock_get.return_value = fake_response(200, json_data=[{"stable_id": "ENST1"}])

        template, context = views.search_link(self.request, "ENSG00000140943")

        self.assertEqual(template, "search_result.html")
        self.assertEqual(context["search_result"], [{"stable_id": "ENST1"}])
        self.assertIsNone(context["search_error"])
        self.assertEqual(mock_get.call_args.kwargs["timeout"], views.SEARCH_API_TIMEOUT)

    def test_non_200_renders_error_and_logs_status(self, mock_get, mock_render):
        mock_get.return_value = fake_response(504, text="Gateway Timeout")

        with self.assertLogs("tark", level="ERROR") as logs:
            template, context = views.search_link(self.request, "ENSG00000140943")

        self.assertEqual(template, "search_result.html")
        self.assertEqual(context["search_result"], [])
        self.assertEqual(context["search_error"], views.SEARCH_ERROR_MESSAGE)
        self.assertIn("status=504", logs.output[0])
        self.assertIn("ENSG00000140943", logs.output[0])
        self.assertIn("Gateway Timeout", logs.output[0])

    def test_request_exception_renders_error(self, mock_get, mock_render):
        mock_get.side_effect = requests.Timeout("read timed out")

        with self.assertLogs("tark", level="ERROR") as logs:
            template, context = views.search_link(self.request, "ENSG00000140943")

        self.assertEqual(template, "search_result.html")
        self.assertEqual(context["search_error"], views.SEARCH_ERROR_MESSAGE)
        self.assertIn("read timed out", logs.output[0])

    def test_invalid_json_renders_error(self, mock_get, mock_render):
        response = fake_response(200, text="<html>oops</html>")
        response.json.side_effect = ValueError("no json")
        mock_get.return_value = response

        with self.assertLogs("tark", level="ERROR") as logs:
            template, context = views.search_link(self.request, "ENSG00000140943")

        self.assertEqual(context["search_error"], views.SEARCH_ERROR_MESSAGE)
        self.assertIn("invalid JSON", logs.output[0])
