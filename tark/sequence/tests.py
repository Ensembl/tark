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

import json
import socket
from io import BytesIO
from unittest import mock
from urllib.error import HTTPError, URLError

from django.test import RequestFactory, SimpleTestCase, override_settings

from sequence import views
from tark_web.utils.sequtils import TarkSeqUtils


def reply(body):
    response = mock.MagicMock()
    response.read.return_value = body.encode("utf-8")
    return response


# ./manage.py test sequence --settings=tark.settings.test
@mock.patch("tark_web.utils.sequtils.urlopen")
class AlignmentServiceCallTest(SimpleTestCase):
    """
    Requests must not wait on a stalled EBI alignment service until gunicorn's
    --timeout kills the worker.
    """

    def call_service_timeouts(self, mock_urlopen):
        """Make every kind of call and return the timeout each one used."""
        mock_urlopen.return_value = reply("FINISHED")
        TarkSeqUtils.serviceRun(b"data")
        TarkSeqUtils.serviceRunClustal(b"data")
        TarkSeqUtils.serviceGetStatus("job-1")
        self.assertEqual(mock_urlopen.call_count, 3)
        return [call.kwargs["timeout"] for call in mock_urlopen.call_args_list]

    @override_settings(ALIGNMENT_SERVICE_TIMEOUT_SECONDS=7)
    def test_every_call_uses_the_configured_timeout(self, mock_urlopen):
        self.assertEqual(self.call_service_timeouts(mock_urlopen), [7, 7, 7])

    @override_settings(ALIGNMENT_SERVICE_TIMEOUT_SECONDS=0)
    def test_zero_means_no_timeout(self, mock_urlopen):
        self.assertEqual(self.call_service_timeouts(mock_urlopen), [None, None, None])

    def test_success_returns_reply(self, mock_urlopen):
        mock_urlopen.return_value = reply("emboss_needle-job-1")
        self.assertEqual(TarkSeqUtils.serviceRun(b"data"), "emboss_needle-job-1")

    def test_failures_return_none(self, mock_urlopen):
        failures = [
            socket.timeout("timed out"),
            URLError("connection refused"),
            HTTPError("https://example.org", 500, "Server Error", {}, BytesIO(b"")),
        ]
        for failure in failures:
            mock_urlopen.side_effect = failure
            with self.subTest(failure=failure), self.assertLogs("tark", level="ERROR") as logs:
                self.assertIsNone(TarkSeqUtils.serviceRun(b"data"))
                self.assertIsNone(TarkSeqUtils.serviceRunClustal(b"data"))
                # This used to call quit(), raising SystemExit in the request thread.
                self.assertIsNone(TarkSeqUtils.serviceGetStatus("job-1"))
            self.assertEqual(len(logs.output), 3)


@mock.patch("tark_web.utils.sequtils.urlopen", side_effect=socket.timeout("timed out"))
class AlignmentViewsServiceDownTest(SimpleTestCase):

    def setUp(self):
        self.factory = RequestFactory()

    @mock.patch.object(TarkSeqUtils, "fetch_cds_sequence", return_value="ACGT")
    def test_align_cds_sequence_shows_error_page(self, mock_fetch, mock_urlopen):
        request = self.factory.get("/web/align_cds/")
        with self.assertLogs("tark", level="ERROR"):
            response = views.align_cds_sequence(request, "transcript",
                                                "ENST1", "1", "100", "GRCh38", "Ensembl",
                                                "ENST2", "1", "100", "GRCh38", "Ensembl")

        self.assertEqual(response.status_code, 503)
        self.assertIn(views.ALIGNMENT_SERVICE_ERROR, response.content.decode())

    @mock.patch.object(TarkSeqUtils, "fetch_fasta_sequence", return_value=">ENST1\nACGT\n")
    def test_align_sequence_shows_error_page(self, mock_fetch, mock_urlopen):
        request = self.factory.get("/web/align/")
        with self.assertLogs("tark", level="ERROR"):
            response = views.align_sequence(request, "transcript", "ENST1", "1", "ENST2", "1", "dna")

        self.assertEqual(response.status_code, 503)
        self.assertIn(views.ALIGNMENT_SERVICE_ERROR, response.content.decode())

    @mock.patch.object(TarkSeqUtils, "fetch_fasta_sequence", return_value=">ENST1\nACGT\n")
    def test_clustal_returns_json_error(self, mock_fetch, mock_urlopen):
        transcript = {"transcript1_stable_id": "ENST1.1", "transcript1_release": "100",
                      "transcript1_assembly": "GRCh38", "transcript1_source": "Ensembl"}
        other = {"transcript2_stable_id": "ENST2.1", "transcript2_release": "100",
                 "transcript2_assembly": "GRCh38", "transcript2_source": "Ensembl"}
        request = self.factory.post("/web/call_align_sequence_clustal/",
                                    data=json.dumps({"payload_data_list": [transcript, other]}),
                                    content_type="application/json")
        with self.assertLogs("tark", level="ERROR"):
            response = views.call_align_sequence_clustal(request)

        self.assertEqual(response.status_code, 503)
        self.assertEqual(json.loads(response.content), {"error": views.ALIGNMENT_SERVICE_ERROR})

    def test_check_service_status_returns_json_error(self, mock_urlopen):
        request = self.factory.get("/web/check_service_status/job-1")
        with self.assertLogs("tark", level="ERROR"):
            response = views.check_service_status(request, "job-1")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(json.loads(response.content)["error"], views.ALIGNMENT_SERVICE_ERROR)
