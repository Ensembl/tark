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

Guards against N+1 queries in the transcript API: the number of queries must
not depend on how many transcripts (or releases, genes, exons) come back.
If one of these fails after a change, look for a per-row query before
raising the expected number.
"""

from django.db import connections, router
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase

from transcript.models import Transcript
from transcript.tests.synthetic_transcripts import SYMBOL, SyntheticGene

EXPAND = "transcript_release_set,genes,translations"


# ./manage.py test transcript.tests.test_query_counts --settings=tark.settings.test
class TranscriptSearchQueryCountTest(APITestCase):
    databases = {"default", "tark"}

    @classmethod
    def setUpTestData(cls):
        cls.gene = SyntheticGene()

    def search(self, identifier, expand=EXPAND):
        url = "/api/transcript/search/?identifier_field=" + identifier
        if expand:
            url += "&expand=" + expand
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_symbol_search_query_count(self):
        # 12 transcripts in 2 genes, 3-5 releases each. 9 queries: the search,
        # assemblies, release sets, genes, gene names, translations, MANE
        # release sources, and one MANE query per direction.
        with self.assertNumQueries(9):
            results = self.search(SYMBOL)
        self.assertEqual(len(results), 12)

    def test_single_transcript_search_query_count(self):
        # Same queries minus one: an Ensembl transcript alone needs only the
        # Ensembl-to-RefSeq MANE query.
        with self.assertNumQueries(8):
            results = self.search("ENST00000000001")
        self.assertEqual(len(results), 1)

    def test_refseq_cds_hgvs_search_query_count(self):
        # This search builds a new queryset from the RefSeq transcript's
        # location, so eager loading must still apply to it. All 12 synthetic
        # transcripts overlap c.100. 12 queries: the RefSeq transcript, its
        # assembly and translation, then the same 9 as a symbol search.
        with self.assertNumQueries(12):
            results = self.search("NM_000001.1:c.100C>T")
        self.assertEqual(len(results), 12)
        self.assertEqual([t["stable_id"] for t in results], sorted(t["stable_id"] for t in results))
        self.assertEqual(len(results[0]["genes"]), 1)

    def test_search_without_expand_loads_no_relations(self):
        # The search, assemblies, MANE release sources and one MANE query per
        # direction.
        with self.assertNumQueries(5):
            results = self.search(SYMBOL, expand=None)
        self.assertNotIn("genes", results[0])

    def test_gene_names_are_the_primary_hgnc_names(self):
        # The synthetic gene also has a non-primary alias name, which must not be used.
        for transcript in self.search(SYMBOL):
            self.assertEqual([gene["name"] for gene in transcript["genes"]], [SYMBOL])

    def test_list_page_with_everything_expanded_query_count(self):
        # A full page of 10 transcripts with 3 exons each. 12 queries: count,
        # page, assemblies, release sets, genes, gene names, translations, exon
        # links, exon sequences, MANE release sources, and one MANE query per
        # direction.
        with self.assertNumQueries(12):
            response = self.client.get("/api/transcript/?expand_all=true")
        self.assertEqual(len(response.json()["results"]), 10)

    def test_detail_cds_info_uses_exon_sequences(self):
        # The exon sequences are only used to compute cds_info: the poly-A tail
        # (from the last exon's sequence) is trimmed from the coding sequence.
        with self.assertNumQueries(11):
            response = self.client.get("/api/transcript/stable_id_with_version/"
                                       "?stable_id_with_version=ENST00000000001.1&assembly_name=&expand_all=true")
        transcript = response.json()["results"][0]
        self.assertEqual(len(transcript["exons"]), 3)
        self.assertEqual(transcript["cds_info"]["cds_seq"], "ATGGCCAAAGGGTTTCCCGGGAAACCCTAAT")

    def test_related_rows_are_complete(self):
        by_id = {t["stable_id"]: t for t in self.search(SYMBOL)}
        ensembl = by_id["ENST00000000001"]
        self.assertEqual([r["shortname"] for r in ensembl["transcript_release_set"]],
                         ["100", "101", "102", "103", "104"])
        self.assertEqual({r["source"] for r in ensembl["transcript_release_set"]}, {"Ensembl"})
        self.assertEqual({r["assembly"] for r in ensembl["transcript_release_set"]}, {"GRCh38"})
        self.assertEqual(ensembl["genes"][0]["assembly"], "GRCh38")
        self.assertEqual(len(ensembl["translations"]), 1)
        self.assertEqual(ensembl["translations"][0]["assembly"], "GRCh38")
        self.assertNotIn("exons", ensembl)


# ./manage.py test transcript.tests.test_query_counts --settings=tark.settings.test
class TranscriptListPageQueryTest(APITestCase):
    """
    The query for a page of transcripts must not join the assembly table: on
    the real database (1.4M transcripts) MySQL then hash-joins the two-row
    assembly table and sorts every transcript to return ten, which runs into
    the per-query time limit. Without the join it reads ten rows of the
    primary key.
    """
    databases = {"default", "tark"}

    @classmethod
    def setUpTestData(cls):
        cls.gene = SyntheticGene()

    def transcript_queries(self, url):
        with CaptureQueriesContext(connections[router.db_for_read(Transcript)]) as captured:
            response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        queries = [q["sql"] for q in captured.captured_queries if "FROM `transcript`" in q["sql"]]
        self.assertTrue(queries)
        return response.json(), queries

    def test_list_page_does_not_join_assembly(self):
        body, queries = self.transcript_queries("/api/transcript/")
        for sql in queries:
            self.assertNotIn("JOIN `assembly`", sql)
        self.assertEqual(len(body["results"]), 10)
        self.assertEqual({t["assembly"] for t in body["results"]}, {"GRCh38"})

    def test_assembly_name_filter_does_not_join_assembly(self):
        body, queries = self.transcript_queries("/api/transcript/?assembly_name=grch38")
        for sql in queries:
            self.assertNotIn("JOIN `assembly`", sql)
        self.assertEqual(body["count"], 12)

    def test_assembly_name_filter_without_a_match(self):
        response = self.client.get("/api/transcript/?assembly_name=GRCh37")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 0)
