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

from __future__ import unicode_literals
from rest_framework import generics
from transcript.models import Transcript
from transcript.drf.serializers import TranscriptSerializer, \
    TranscriptDiffSerializer, TranscriptSearchSerializer, \
    TranscriptDataTableSerializer, TranscriptManeSerializer
from transcript.drf.filters import TranscriptFilterBackend, \
    TranscriptDiffFilterBackend, TranscriptSearchFilterBackend, TranscriptDetailFilterBackend
from tark.utils.diff_utils import DiffUtils
from tark.views import DataTableListApi
from tark.utils.schema_utils import SchemaUtils
from rest_framework.pagination import PageNumberPagination
from tark_web.utils.apiutils import ApiUtils
from translation.models import Translation
from rest_framework.exceptions import APIException, NotFound, ValidationError
from rest_framework.response import Response
from tark.request_deadline import RequestDeadlineExceeded
from tark.utils.request_utils import RequestUtils
from django.db.models import Prefetch
from exon.models import Exon, ExonTranscript
from gene.models import Gene
from genenames.models import GeneNames
from release.models import ReleaseSet

import logging
from tark.utils.exon_utils import ExonUtils

# Get an instance of a logger
logger = logging.getLogger(__name__)


class NotPaginatedSetPagination(PageNumberPagination):
    page_size = None


def requested_expansions(query_params):
    """
    The related fields a request asks TranscriptSerializer to include, read
    the same way as SerializerMixin.set_related_fields: ?expand=a,b or
    ?expand_all=true.
    """
    if 'expand' in query_params:
        return {entry.strip() for entry in query_params['expand'].split(',') if entry.strip()}
    if query_params.get('expand_all') == 'true':
        return set(TranscriptSerializer.MANY2ONE_SERIALIZER) | set(TranscriptSerializer.ONE2MANY_SERIALIZER)
    return set()


def eager_load_transcripts(queryset, query_params):
    """
    Load the related rows the serializer will read, in a fixed number of
    queries however many transcripts are returned, and nothing it won't read.

    The custom HGNCField descriptor on Gene.name is not batched by
    django-auto-prefetch, so gene names are prefetched here, with the same
    primary HGNC name filter the descriptor applies.

    The assembly is prefetched, not joined: with the join, MySQL hash-joins
    the two-row assembly table and sorts the whole transcript table to find
    one page, instead of reading the first rows of the primary key.
    """
    expand = requested_expansions(query_params)

    queryset = queryset.prefetch_related('assembly')
    if 'sequence' in expand:
        queryset = queryset.select_related('sequence')
    if 'transcript_release_set' in expand:
        queryset = queryset.prefetch_related(
            Prefetch('transcript_release_set', queryset=ReleaseSet.objects.select_related('assembly', 'source')))
    if 'genes' in expand:
        queryset = queryset.prefetch_related(
            Prefetch('genes', queryset=Gene.objects.select_related('assembly')),
            Prefetch('genes__name', queryset=GeneNames.objects.filter(primary_id=1, source='HGNC')))
    if 'translations' in expand:
        queryset = queryset.prefetch_related(
            Prefetch('translations', queryset=Translation.objects.select_related('assembly')))
    if 'exons' in expand:
        # The serializer reads exons through the exon_transcript rows (for exon_order).
        queryset = queryset.prefetch_related(
            Prefetch('exontranscript_set', queryset=ExonTranscript.objects.select_related('exon__assembly')))
    return queryset


class TranscriptManeList(generics.ListAPIView):
    serializer_class = TranscriptManeSerializer
    pagination_class = NotPaginatedSetPagination

    def get_queryset(self):
        queryset = Transcript.fetch_mane_transcript_and_type()
        return queryset


class TranscriptList(generics.ListAPIView):
    queryset = Transcript.objects.all()
    serializer_class = TranscriptSerializer
    filter_backends = (TranscriptFilterBackend,)

    def get_queryset(self):
        return eager_load_transcripts(Transcript.objects.order_by('pk'), self.request.query_params)


class TranscriptDatatableView(DataTableListApi):
    serializer_class = TranscriptDataTableSerializer
    search_parameters = SchemaUtils.get_field_names(app_name='transcript', model_name='transcript', exclude_pk=False,
                                                    include_parents_=True,
                                                    exclude_fields=["loc_strand", "loc_region", "loc_checksum",
                                                                    "exon_set_checksum",
                                                                    "transcript_checksum"],
                                                    include_fields=["genes"])
    default_order_by = 1


class TranscriptDetail(generics.ListAPIView):
    queryset = Transcript.objects.all()
    serializer_class = TranscriptSerializer
    filter_backends = (TranscriptDetailFilterBackend,)

    def get_queryset(self):
        return eager_load_transcripts(Transcript.objects.order_by('pk'), self.request.query_params)


class TranscriptDiff(generics.ListAPIView):
    queryset = Transcript.objects.all()
    serializer_class = TranscriptDiffSerializer
    filter_backends = (TranscriptDiffFilterBackend,)

    def get(self, request, *args, **kwargs):

        render_as_string = request.query_params.get("render_as_string", "False")
        # get diff me transcript
        params_diff_me = RequestUtils.get_query_params(request, "diff_me")
        diff_me_transcript = self.get_search_results(request, params_diff_me, attach_translation_seq=True,
                                                     attach_exon_seq=True, attach_mane=True, attach_cds=True)

        # get diff with trancscript
        params_diff_with = RequestUtils.get_query_params(request, "diff_with")
        diff_with_transcript = self.get_search_results(request, params_diff_with, attach_translation_seq=True,
                                                       attach_exon_seq=True, attach_mane=True, attach_cds=True)
        # compare the two transcripts
        compare_results = DiffUtils.compare_transcripts(diff_me_transcript, diff_with_transcript)

        # print("===========compare_results===============")
        # print(compare_results)

        if len(compare_results["exonsets_diffme2diffwith"]) >= len(compare_results["exonsets_diffwith2diffme"]):
            exonsets_diff = compare_results["exonsets_diffme2diffwith"]
            reversed = False
        else:
            exonsets_diff = compare_results["exonsets_diffwith2diffme"]
            reversed = True

        if "True" in render_as_string:
            from django.template.loader import render_to_string
            gene_include_html = render_to_string('gene_include.html', {'diff_result': compare_results})
            transcript_include_html = render_to_string('transcript_include.html', {'diff_result': compare_results})
            translation_include_html = render_to_string('translation_include.html', {'diff_result': compare_results})
            exonset_include_html = render_to_string('exonset_include.html',
                                                    {'diff_result': compare_results, 'exonsets_diff': exonsets_diff,
                                                     'reversed': reversed})
            rendered_result = {"gene": gene_include_html, "transcript": transcript_include_html,
                               "translation": translation_include_html,
                               "exonset": exonset_include_html}
            return Response(rendered_result)

        return Response(compare_results)

    @staticmethod
    def describe_diff_query(diff_query_params):
        stable_id = diff_query_params.get("stable_id") or ""
        if diff_query_params.get("stable_id_version"):
            stable_id += "." + diff_query_params["stable_id_version"]
        return "%s in release %s (%s, %s)" % (
            stable_id, diff_query_params.get("release_short_name"),
            diff_query_params.get("assembly_name"), diff_query_params.get("source_name"))

    def get_search_results(self, request, diff_query_params, attach_translation_seq=True, attach_exon_seq=True,
                           attach_gene=True, attach_mane=True, attach_cds=True):

        query_url = "/api/transcript/?"

        query_param_string = RequestUtils.get_query_param_string(diff_query_params)
        query_url = query_url + query_param_string

        response = ApiUtils.internal_get(request, query_url)
        if response.status_code == 503:
            # A query hit the per-query limit or the request deadline; the
            # deadline middleware turns this into the 503 "took too long" response.
            raise RequestDeadlineExceeded("transcript lookup for the diff took too long")
        if response.status_code != 200:
            # internal_get has already logged why.
            raise APIException("Could not look up the transcript to compare.")
        search_result = response.json()

        # The comparison needs exactly one transcript on each side.
        found = search_result.get("count")
        if found != 1:
            description = self.describe_diff_query(diff_query_params)
            if not found:
                raise NotFound("Transcript not found: " + description)
            raise ValidationError("%s transcripts match %s; give the stable ID with its version."
                                  % (found, description))

        if search_result is not None and "count" in search_result and search_result[
            "count"] == 1 and "results" in search_result:
            search_result = search_result["results"][0]

            if "transcript_release_set" in search_result:
                for release_set in search_result["transcript_release_set"]:
                    if "release_short_name" in diff_query_params and "shortname" in release_set:
                        if diff_query_params["release_short_name"] == release_set["shortname"]:
                            search_result["transcript_release_set"] = release_set
                    # handle mane
                    if attach_mane is True:
                        pass

            if attach_translation_seq is True:
                if "translations" in search_result and len(search_result["translations"]) > 0:
                    translation = search_result["translations"][0]

                    if "translation_id" in translation:
                        tl_translation_id = translation["translation_id"]
                        tl_query_set = Translation.objects.filter(translation_id=tl_translation_id).select_related(
                            'sequence')
                        if tl_query_set is not None and len(tl_query_set) == 1:
                            tl_obj = tl_query_set[0]
                            translation["sequence"] = tl_obj.sequence.sequence
                            translation["seq_checksum"] = tl_obj.sequence.seq_checksum
                            search_result["translations"] = translation

            if attach_exon_seq is True:
                if "exons" in search_result:
                    all_exons = search_result["exons"]
                    exon_sequences = Exon.fetch_sequences(
                        exon_ids=[exon["exon_id"] for exon in all_exons if "exon_id" in exon])
                    new_exons = []
                    for exon in all_exons:
                        if "exon_id" in exon and exon["exon_id"] in exon_sequences:
                            exon["sequence"], exon["seq_checksum"] = exon_sequences[exon["exon_id"]]
                            new_exons.append(exon)

                    if len(new_exons) > 0:
                        search_result["exons"] = new_exons

            if attach_gene is True:
                if "genes" in search_result:
                    gene = search_result["genes"][0]
                    search_result["gene"] = gene

            if attach_cds is True:
                if "translations" in search_result and len(search_result['translations']) > 0:
                    cds_info = ExonUtils.fetch_cds_info(search_result)
                    if cds_info:
                        search_result["cds_info"] = cds_info

        return search_result


class TranscriptSearch(generics.ListAPIView):
    queryset = Transcript.objects.all()
    serializer_class = TranscriptSearchSerializer
    filter_backends = (TranscriptSearchFilterBackend,)
    pagination_class = NotPaginatedSetPagination

    def get_queryset(self):
        return Transcript.objects.all()

    def filter_queryset(self, queryset):
        # Eager-load (and order) after filtering, so it applies to the queryset
        # that is actually serialized: a RefSeq CDS HGVS search such as
        # NM_004006.2:c.4375C>T returns a new queryset instead of filtering this one.
        queryset = super(TranscriptSearch, self).filter_queryset(queryset)
        return eager_load_transcripts(queryset.order_by('pk'), self.request.query_params)

    def get(self, request, *args, **kwargs):
        result = super(TranscriptSearch, self).get(request, *args, **kwargs)
        return result
