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

from django.db import models
from rest_framework import serializers
from drf_spectacular.utils import extend_schema_field
from tark_drf.utils.drf_mixin import SerializerMixin
from assembly.drf.serializers import AssemblySerializer
from release.drf.serializers import ReleaseSetSerializer

from tark_drf.utils.drf_fields import AssemblyField, CommonFields, \
    TranscriptFieldEns, TranscriptFieldRefSeq, TranscriptFieldRelationshipType
from release.models import TranscriptReleaseTag, \
    TranscriptReleaseTagRelationship
from transcript.models import Transcript
from sequence.drf.serializers import SequenceSerializer
from gene.drf.serializers import GeneSerializer
from exon.drf.serializers import ExonTranscriptSerializer, ExonSerializer
from translation.drf.serializers import TranslationSerializer
import json
from tark.utils.exon_utils import ExonUtils
from exon.models import Exon


@extend_schema_field(str)
class HgncNameField(serializers.RelatedField):
    def to_representation(self, value):
        if value is not None:
            return value.name
        return None


class TranscriptReleaseTagRelationshipSerializer(SerializerMixin, serializers.ModelSerializer):
    transcript_release_object = TranscriptFieldEns(read_only=True)
    transcript_release_subject = TranscriptFieldRefSeq(read_only=True)
    relationship_type = TranscriptFieldRelationshipType(read_only=True)

    class Meta:
        model = TranscriptReleaseTagRelationship
        fields = '__all__'


class TranscriptReleaseTagSerializer(serializers.ModelSerializer):
    ONE2MANY_SERIALIZER = {TranscriptReleaseTag.ONE2MANY_RELATED['TRANSCRIPTRELEASETAGRELATIONSHIP']:
                               TranscriptReleaseTagRelationshipSerializer}

    class Meta:
        model = TranscriptReleaseTag
        fields = '__all__'


class TranscriptManeSerializer(serializers.Serializer):
    ens_stable_id = serializers.CharField()
    ens_stable_id_version = serializers.CharField()
    refseq_stable_id = serializers.CharField()
    refseq_stable_id_version = serializers.CharField()
    mane_type = serializers.CharField()
    ens_gene_name = serializers.CharField()



class TranscriptGeneSerializer(serializers.ModelSerializer):
    assembly = AssemblyField(read_only=True)
    exons = ExonSerializer(many=True)
    translations = TranslationSerializer(many=True)

    class Meta:
        model = Transcript
        fields = CommonFields.COMMON_FIELD_SET + ('exon_set_checksum', 'transcript_checksum',
                                                  'exons', 'translations', 'biotype') + (
            'three_prime_utr_start', 'three_prime_utr_end', 'three_prime_utr_seq', 'three_prime_utr_checksum',
            'five_prime_utr_start', 'five_prime_utr_end', 'five_prime_utr_seq', 'five_prime_utr_checksum')



class TranscriptListSerializer(serializers.ListSerializer):
    """
    Looks up the MANE matches (and, when exons and translations are expanded,
    the exon sequences used for cds_info) of every transcript in the list with
    a fixed number of queries, rather than several queries per transcript.
    """

    def to_representation(self, data):
        transcripts = list(data.all() if isinstance(data, models.manager.BaseManager) else data)
        transcript_ids = [transcript.pk for transcript in transcripts]
        self.child.mane_by_transcript_id = Transcript.fetch_mane_for_transcript_ids(transcript_ids)
        if 'exons' in self.child.fields and 'translations' in self.child.fields:
            self.child.exon_sequences = Exon.fetch_sequences(transcript_ids=transcript_ids)
        try:
            return super().to_representation(transcripts)
        finally:
            self.child.mane_by_transcript_id = None
            self.child.exon_sequences = None


class TranscriptSerializer(SerializerMixin, serializers.ModelSerializer):
    # Set by TranscriptListSerializer while it serializes a list.
    mane_by_transcript_id = None
    exon_sequences = None

    MANY2ONE_SERIALIZER = {Transcript.MANY2ONE_RELATED['SEQUENCE']: SequenceSerializer,
                           Transcript.MANY2ONE_RELATED['ASSEMBLY']: AssemblySerializer}
    ONE2MANY_SERIALIZER = {Transcript.ONE2MANY_RELATED['RELEASE_SET']: ReleaseSetSerializer,
                           Transcript.ONE2MANY_RELATED['GENE']: GeneSerializer,
                           Transcript.ONE2MANY_RELATED['TRANSLATION']: TranslationSerializer,
                           Transcript.ONE2MANY_RELATED['EXONTRANSCRIPT']: ExonTranscriptSerializer,
                           }

    assembly = AssemblyField(read_only=True)

    def to_representation(self, obj):
        data = super().to_representation(obj)
        mane_by_transcript_id = self.mane_by_transcript_id
        if mane_by_transcript_id is None:
            mane_by_transcript_id = Transcript.fetch_mane_for_transcript_ids([obj.pk])
        mane_transcript = mane_by_transcript_id.get(obj.pk)
        if mane_transcript is not None:
            if "mane_transcript_stableid" in mane_transcript:
                data['mane_transcript'] = mane_transcript["mane_transcript_stableid"]
            else:
                data['mane_transcript'] = '-'

            if "mane_transcript_type" in mane_transcript:
                data['mane_transcript_type'] = mane_transcript["mane_transcript_type"]
            else:
                data['mane_transcript_type'] = '-'

        transcript_dict = json.loads(json.dumps(data))
        if "translations" in transcript_dict:
            if "exons" in transcript_dict:
                all_exons = transcript_dict["exons"]
                exon_sequences = self.exon_sequences
                if exon_sequences is None:
                    exon_sequences = Exon.fetch_sequences(
                        exon_ids=[exon["exon_id"] for exon in all_exons if "exon_id" in exon])
                new_exons = []
                for exon in all_exons:
                    if "exon_id" in exon and exon["exon_id"] in exon_sequences:
                        exon["sequence"], exon["seq_checksum"] = exon_sequences[exon["exon_id"]]
                        new_exons.append(exon)

                if len(new_exons) > 0:
                    transcript_dict["exons"] = new_exons
            transcript_with_cds = ExonUtils.fetch_cds_info(transcript_dict)
            if transcript_with_cds is not None:
                data['cds_info'] = transcript_with_cds

        return data

    class Meta:
        model = Transcript
        list_serializer_class = TranscriptListSerializer
        fields = CommonFields.COMMON_FIELD_SET + ('exon_set_checksum', 'transcript_checksum',
                                                  'sequence', 'biotype') + (
            'three_prime_utr_start', 'three_prime_utr_end', 'three_prime_utr_seq', 'three_prime_utr_checksum',
            'five_prime_utr_start', 'five_prime_utr_end', 'five_prime_utr_seq', 'five_prime_utr_checksum')

    def __init__(self, *args, **kwargs):
        super(TranscriptSerializer, self).__init__(*args, **kwargs)
        self.set_related_fields(TranscriptSerializer, **kwargs)


class TranscriptDataTableSerializer(TranscriptSerializer):
    genes = serializers.SerializerMethodField(read_only=True)

    def get_genes(self, obj):
        gene_names = ""
        for gene in obj.genes.all():
            if gene.hgnc:
                return gene.hgnc.name

        return gene_names

    class Meta:
        model = Transcript
        list_serializer_class = TranscriptListSerializer
        fields = CommonFields.COMMON_FIELD_SET + ('genes',)


class TranscriptDiffSerializer(TranscriptSerializer):

    def __init__(self, *args, **kwargs):
        super(TranscriptDiffSerializer, self).__init__(*args, **kwargs)
        self.set_related_fields(TranscriptDiffSerializer, **kwargs)


class TranscriptSearchSerializer(TranscriptSerializer):

    def __init__(self, *args, **kwargs):
        super(TranscriptSearchSerializer, self).__init__(*args, **kwargs)
        self.set_related_fields(TranscriptSearchSerializer, **kwargs)
