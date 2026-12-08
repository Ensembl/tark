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

from django.test import RequestFactory, SimpleTestCase

from tark_web import views
from tark_web.utils.apiutils import InternalApiResponse


@mock.patch("tark_web.views.render", side_effect=lambda request, template, context=None: (template, context))
@mock.patch("tark_web.views.ApiUtils.internal_get")
class SearchLinkTest(SimpleTestCase):

    def setUp(self):
        self.request = RequestFactory().get("/web/search_link/ENSG00000140943")

    def test_success_renders_results(self, mock_get, mock_render):
        mock_get.return_value = InternalApiResponse(200, b'[{"stable_id": "ENST1"}]')

        template, context = views.search_link(self.request, "ENSG00000140943")

        self.assertEqual(template, "search_result.html")
        self.assertEqual(context["search_result"], [{"stable_id": "ENST1"}])
        self.assertIsNone(context["search_error"])
        request_arg, url_arg = mock_get.call_args.args
        self.assertIs(request_arg, self.request)
        self.assertTrue(url_arg.startswith("/api/transcript/search/?"))
        self.assertTrue(url_arg.endswith("&identifier_field=ENSG00000140943"))

    def test_error_status_renders_error_and_logs_status(self, mock_get, mock_render):
        mock_get.return_value = InternalApiResponse(500, b"<html>\n  <body>Server Error</body>\n</html>")

        with self.assertLogs("tark", level="ERROR") as logs:
            template, context = views.search_link(self.request, "ENSG00000140943")

        self.assertEqual(template, "search_result.html")
        self.assertEqual(context["search_result"], [])
        self.assertEqual(context["search_error"], views.SEARCH_ERROR_MESSAGE)
        self.assertEqual(len(logs.output), 1)
        self.assertIn("status=500", logs.output[0])
        self.assertIn("ENSG00000140943", logs.output[0])
        # The body snippet is collapsed onto one log line.
        self.assertIn("<html> <body>Server Error</body> </html>", logs.output[0])

    def test_invalid_json_renders_error(self, mock_get, mock_render):
        mock_get.return_value = InternalApiResponse(200, b"<html>oops</html>")

        with self.assertLogs("tark", level="ERROR") as logs:
            template, context = views.search_link(self.request, "ENSG00000140943")

        self.assertEqual(context["search_error"], views.SEARCH_ERROR_MESSAGE)
        self.assertIn("invalid JSON", logs.output[0])
