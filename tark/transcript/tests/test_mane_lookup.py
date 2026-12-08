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

from django.db import connections
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase

from transcript.models import Transcript
from transcript.tests.synthetic_transcripts import SYMBOL, SyntheticGene

SEARCH_URL = "/api/transcript/search/?identifier_field={}&expand=transcript_release_set,genes,translations"


# ./manage.py test transcript.tests.test_mane_lookup --settings=tark.settings.test
class ManeLookupTest(APITestCase):
    databases = {"default", "tark"}

    @classmethod
    def setUpTestData(cls):
        cls.gene = SyntheticGene()

    def all_ids(self):
        return [t.pk for t in self.gene.ensembl + self.gene.refseq]

    def test_matches_in_both_directions(self):
        ens, ref = self.gene.ensembl, self.gene.refseq

        matches = Transcript.fetch_mane_for_transcript_ids(self.all_ids())

        self.assertEqual(matches, {
            ens[0].pk: {"mane_transcript_stableid": "NM_000001.1", "mane_transcript_type": "MANE SELECT"},
            ens[1].pk: {"mane_transcript_stableid": "NM_000002.1", "mane_transcript_type": "MANE PLUS CLINICAL"},
            ref[0].pk: {"mane_transcript_stableid": "ENST00000000001.1", "mane_transcript_type": "MANE SELECT"},
            ref[1].pk: {"mane_transcript_stableid": "ENST00000000002.1",
                        "mane_transcript_type": "MANE PLUS CLINICAL"},
        })

    def test_fixed_number_of_queries(self):
        # One query for the release sources, one MANE query per direction.
        with self.assertNumQueries(3):
            Transcript.fetch_mane_for_transcript_ids(self.all_ids())

    def test_single_transcript_helper(self):
        ens = self.gene.ensembl
        self.assertEqual(Transcript.fetch_mane_transcript_and_type(transcript_id=ens[0].pk),
                         {"mane_transcript_stableid": "NM_000001.1", "mane_transcript_type": "MANE SELECT"})
        self.assertIsNone(Transcript.fetch_mane_transcript_and_type(transcript_id=ens[2].pk))
        self.assertEqual(Transcript.fetch_mane_for_transcript_ids([]), {})

    def test_search_results_carry_mane_fields(self):
        response = self.client.get(SEARCH_URL.format(SYMBOL))

        by_id = {t["stable_id"]: t for t in response.json()}
        self.assertEqual(len(by_id), 12)
        self.assertEqual(by_id["ENST00000000001"]["mane_transcript"], "NM_000001.1")
        self.assertEqual(by_id["NM_000002"]["mane_transcript_type"], "MANE PLUS CLINICAL")
        self.assertNotIn("mane_transcript", by_id["ENST00000000003"])

    def test_search_runs_mane_queries_once_per_list(self):
        with CaptureQueriesContext(connections["default"]) as ctx:
            self.client.get(SEARCH_URL.format(SYMBOL))

        mane_queries = [q for q in ctx.captured_queries if "relationship_type" in q["sql"]]
        self.assertEqual(len(mane_queries), 2)
