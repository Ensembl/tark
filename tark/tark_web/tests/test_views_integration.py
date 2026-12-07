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
from rest_framework.test import APITestCase

from tark import views as tark_views
from tark_web import views
from tark_web.utils.apiutils import InternalApiResponse


def no_http(*args, **kwargs):
    raise AssertionError("Web views must call Tark's API in-process, not over HTTP")


# ./manage.py test tark_web.tests.test_views_integration --settings=tark.settings.test
@mock.patch.object(requests.Session, "send", side_effect=no_http)
@mock.patch("transcript.utils.search_utils.SearchUtils.get_lrg_id_from_hgnc_name", return_value=None)
class WebViewsInProcessApiTest(APITestCase):
    """
    The web pages read their data from Tark's own REST API. These tests load
    them against fixture data with all outgoing HTTP blocked, so they fail if a
    page goes back to calling the API over the network.
    """
    fixtures = ['assembly', 'gene', 'gene_names', 'release_set', 'sequence', 'transcript']

    def test_search_link(self, mock_lrg, mock_send):
        response = self.client.get("/web/search_link/ENST00000380152")

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["search_error"])
        stable_ids = [result["stable_id"] for result in response.context["search_result"]]
        self.assertEqual(stable_ids, ["ENST00000380152"])

    def test_search_link_by_gene(self, mock_lrg, mock_send):
        response = self.client.get("/web/search_link/ENSG00000161533")

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["search_error"])
        stable_ids = [result["stable_id"] for result in response.context["search_result"]]
        self.assertEqual(stable_ids, ["ENST00000293217"])

    def test_search_link_past_request_deadline_shows_search_error(self, mock_lrg, mock_send):
        # The request starts at t=0 and every query after that sees t=1000s.
        clock = iter([0.0])
        with mock.patch("tark.request_deadline.time.monotonic", side_effect=lambda: next(clock, 1000.0)), \
                self.assertLogs("tark", level="ERROR") as logs:
            response = self.client.get("/web/search_link/ENST00000380152")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["search_error"], views.SEARCH_ERROR_MESSAGE)
        self.assertEqual(response.context["search_result"], [])
        self.assertIn("request deadline", logs.output[0])
        self.assertIn("status=503", logs.output[1])

    def assert_search_error_page(self, response):
        """The browser gets the results page with the error banner, not the bare search form."""
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "search_result.html")
        self.assertEqual(response.context["search_error"], views.SEARCH_ERROR_MESSAGE)
        html = response.content.decode()
        self.assertIn('class="alert alert-danger"', html)
        self.assertIn(views.SEARCH_ERROR_MESSAGE, html)

    def past_deadline(self):
        # The request starts at t=0 and every query after that sees t=1000s.
        clock = iter([0.0])
        return mock.patch("tark.request_deadline.time.monotonic", side_effect=lambda: next(clock, 1000.0))

    def test_search_form_get_past_request_deadline_shows_search_error(self, mock_lrg, mock_send):
        with self.past_deadline(), self.assertLogs("tark", level="ERROR"):
            response = self.client.get("/web/search/", {"identifier": "ENST00000380152"})
        self.assert_search_error_page(response)

    def test_search_form_post_past_request_deadline_shows_search_error(self, mock_lrg, mock_send):
        with self.past_deadline(), self.assertLogs("tark", level="ERROR"):
            # Form-encoded like the browser's search box (APIClient defaults to JSON here).
            response = self.client.post("/web/search/", {"search_identifier": "ENST00000380152"}, format="multipart")
        self.assert_search_error_page(response)

    def test_search_link_past_request_deadline_shows_banner(self, mock_lrg, mock_send):
        with self.past_deadline(), self.assertLogs("tark", level="ERROR"):
            response = self.client.get("/web/search_link/ENST00000380152")
        self.assert_search_error_page(response)

    def test_successful_search_has_no_error_banner(self, mock_lrg, mock_send):
        response = self.client.get("/web/search/", {"identifier": "ENST00000380152"})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('class="alert alert-danger"', response.content.decode())

    def test_search_home(self, mock_lrg, mock_send):
        response = self.client.get("/web/search/", {"identifier": "ENST00000380152"})

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "search_result.html")
        self.assertEqual(response.context["search_result"][0]["stable_id"], "ENST00000380152")

    def test_transcript_details(self, mock_lrg, mock_send):
        response = self.client.get("/web/transcript_details/ENST00000293217.10/ENSG00000161533/")

        self.assertEqual(response.status_code, 200)
        details = response.context["transcript_details"]
        self.assertEqual(details["stable_id"], "ENST00000293217")
        self.assertEqual(details["stable_id_version"], 10)
        self.assertEqual(details["genes"][0]["stable_id"], "ENSG00000161533")
        self.assertEqual([t["stable_id"] for t in response.context["transcript_history"]], ["ENST00000293217"])

    # The diff page (POST /web/diff/) calls /api/transcript/diff/ in-process.

    def post_diff(self, diff_me="ENST00000293217.10", diff_with="ENST00000293217.10"):
        return self.client.post("/web/diff/", {
            "diff_me_stable_id": diff_me, "diff_me_assembly": "GRCh38",
            "diff_me_release": "96", "diff_me_source": "Ensembl",
            "diff_with_stable_id": diff_with, "diff_with_assembly": "GRCh38",
            "diff_with_release": "96", "diff_with_source": "Ensembl",
        }, format="multipart")

    def test_diff_page_shows_the_comparison(self, mock_lrg, mock_send):
        response = self.post_diff()

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "diff_compare_result.html")
        self.assertEqual(response.context["diff_result"]["results"]["diff_me_stable_id"], "ENST00000293217")
        html = response.content.decode()
        self.assertNotIn("No results for the given query", html)
        self.assertNotIn('class="alert alert-danger"', html)

    def test_diff_page_transcript_not_found_shows_no_results(self, mock_lrg, mock_send):
        response = self.post_diff(diff_with="ENST00000999999.1")

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn("No results for the given query", html)
        self.assertNotIn('class="alert alert-danger"', html)

    def test_diff_page_shows_error_when_the_diff_fails(self, mock_lrg, mock_send):
        with mock.patch("tark_web.views.ApiUtils.internal_get", return_value=InternalApiResponse(503)), \
                self.assertLogs("tark", level="ERROR") as logs:
            response = self.post_diff()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["diff_error"], views.DIFF_ERROR_MESSAGE)
        html = response.content.decode()
        self.assertIn('class="alert alert-danger"', html)
        self.assertIn(views.DIFF_ERROR_MESSAGE, html)
        self.assertNotIn("No results for the given query", html)
        self.assertIn("status=503", logs.output[0])

    # Client-side DataTables data (GET /web/datatable_clientside/<table>/...).

    def test_datatable_clientside_returns_all_rows(self, mock_lrg, mock_send):
        # The page's DataTables request, which always sends serverSide=false.
        response = self.client.get("/web/datatable_clientside/release/GRCh38/96/Ensembl/", {"serverSide": "false"})

        self.assertEqual(response.status_code, 200)
        rows = response.json()["data"]
        self.assertGreater(len(rows), 0)
        self.assertIn("shortname", rows[0])

    def test_datatable_clientside_unknown_table_is_404(self, mock_lrg, mock_send):
        response = self.client.get("/web/datatable_clientside/nosuchtable/GRCh38/96/Ensembl/")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"data": [], "error": tark_views.DATATABLE_ERROR_MESSAGE})

    def test_datatable_clientside_timeout_is_503(self, mock_lrg, mock_send):
        with mock.patch("tark.views.ApiUtils.internal_get", return_value=InternalApiResponse(503)), \
                self.assertLogs("tark", level="ERROR") as logs:
            response = self.client.get("/web/datatable_clientside/release/GRCh38/96/Ensembl/")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["data"], [])
        self.assertIn("Error fetching table release: status=503", logs.output[0])
