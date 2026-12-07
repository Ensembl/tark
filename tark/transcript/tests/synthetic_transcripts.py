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

Builds a realistic gene for query-count tests: one HGNC symbol shared by an
Ensembl gene and a RefSeq gene, each with several transcripts that appear in
several releases, have a translation and exons with sequences, and with MANE
links between Ensembl and RefSeq transcripts.
"""

import datetime

from assembly.models import Assembly
from exon.models import Exon, ExonTranscript
from gene.models import Gene
from genenames.models import GeneNames
from genome.models import Genome
from release.models import (RelationshipType, ReleaseSet, ReleaseSource, TranscriptReleaseTag,
                            TranscriptReleaseTagRelationship)
from sequence.models import Sequence
from session.models import Session
from transcript.models import Transcript, TranscriptGene
from translation.models import Translation, TranslationTranscript

SYMBOL = "SYNTH1"


def checksum(prefix, n):
    """A unique 20-character value for the binary(20) checksum columns."""
    return "{}{:0{}d}".format(prefix, n, 20 - len(prefix))


class SyntheticGene(object):

    def __init__(self, ensembl_transcripts=8, ensembl_releases=5, refseq_transcripts=4, refseq_releases=3):
        self.counter = 0
        self.session = Session.objects.create(client_id="synthetic", status="2")
        genome = Genome.objects.create(name="homo_sapiens", tax_id=9606, session=self.session)
        self.assembly = Assembly.objects.create(genome=genome, assembly_name="GRCh38", session=self.session)

        ensembl = ReleaseSource.objects.create(shortname="Ensembl", description="Ensembl")
        refseq = ReleaseSource.objects.create(shortname="RefSeq", description="RefSeq")
        self.ensembl_releases = [self.release(ensembl, str(100 + i)) for i in range(ensembl_releases)]
        self.refseq_releases = [self.release(refseq, "1{:02d}".format(i)) for i in range(refseq_releases)]
        self.mane_select = RelationshipType.objects.create(shortname="MANE SELECT", version="1")

        GeneNames.objects.create(external_id="HGNC:99999", name=SYMBOL, source="HGNC", primary_id=1,
                                 session=self.session)
        GeneNames.objects.create(external_id="HGNC:99999", name=SYMBOL + "-ALIAS", source="HGNC", primary_id=0,
                                 session=self.session)
        ens_gene = self.gene("ENSG00009999999")
        refseq_gene = self.gene("99999")

        self.ensembl = [self.transcript("ENST0000{:07d}".format(i + 1), ens_gene, self.ensembl_releases, "ENSP")
                        for i in range(ensembl_transcripts)]
        self.refseq = [self.transcript("NM_{:06d}".format(i + 1), refseq_gene, self.refseq_releases, "NP_")
                       for i in range(refseq_transcripts)]

        # MANE: the first Ensembl transcript matches the first RefSeq one in every shared release,
        # the second Ensembl transcript has a MANE Plus Clinical match.
        plus_clinical = RelationshipType.objects.create(shortname="MANE PLUS CLINICAL", version="1")
        for (ens, ref, rel_type) in ((self.ensembl[0], self.refseq[0], self.mane_select),
                                     (self.ensembl[1], self.refseq[1], plus_clinical)):
            for ens_release, ref_release in zip(self.ensembl_releases, self.refseq_releases):
                TranscriptReleaseTagRelationship.objects.create(
                    transcript_release_object=TranscriptReleaseTag.objects.get(feature=ens, release=ens_release),
                    transcript_release_subject=TranscriptReleaseTag.objects.get(feature=ref, release=ref_release),
                    relationship_type=rel_type)

    def next(self):
        self.counter += 1
        return self.counter

    def release(self, source, shortname):
        return ReleaseSet.objects.create(shortname=shortname, description="release " + shortname,
                                         assembly=self.assembly, release_date=datetime.date(2024, 1, 1),
                                         session=self.session, source=source)

    def sequence(self, bases):
        return Sequence.objects.create(seq_checksum=checksum("S", self.next()), sequence=bases, session=self.session)

    def gene(self, stable_id):
        return Gene.objects.create(stable_id=stable_id, stable_id_version=1, assembly=self.assembly,
                                   loc_start=1000, loc_end=9000, loc_strand=1, loc_region="13",
                                   loc_checksum=checksum("GL", self.next()), name_id="HGNC:99999",
                                   gene_checksum=checksum("GC", self.next()), session=self.session)

    def transcript(self, stable_id, gene, releases, protein_prefix):
        exon_bases = ["ATGGCCAAAGGG", "TTTCCCGGGAAA", "CCCTAATAAAAAAAAA"]
        n = self.next()
        transcript = Transcript.objects.create(
            stable_id=stable_id, stable_id_version=1, assembly=self.assembly,
            loc_start=1000 + n, loc_end=9000 + n, loc_strand=1, loc_region="13",
            loc_checksum=checksum("TL", n), exon_set_checksum=checksum("TE", n),
            transcript_checksum=checksum("TC", n), sequence=self.sequence("".join(exon_bases)),
            session=self.session, biotype="protein_coding",
            five_prime_utr_start=1000 + n, five_prime_utr_end=1002 + n, five_prime_utr_seq="",
            three_prime_utr_start=8990 + n, three_prime_utr_end=9000 + n, three_prime_utr_seq="AAAAAAAAA")
        TranscriptGene.objects.create(gene=gene, transcript=transcript, session=self.session)
        for release in releases:
            TranscriptReleaseTag.objects.create(feature=transcript, release=release)

        translation = Translation.objects.create(
            stable_id=protein_prefix + "{:011d}".format(n), stable_id_version=1, assembly=self.assembly,
            loc_start=1003 + n, loc_end=8989 + n, loc_strand=1, loc_region="13",
            loc_checksum=checksum("PL", n), translation_checksum=checksum("PC", n),
            sequence=self.sequence("MAKGFPGK"), session=self.session)
        TranslationTranscript.objects.create(transcript=transcript, translation=translation, session=self.session)

        for order, bases in enumerate(exon_bases, start=1):
            m = self.next()
            exon = Exon.objects.create(
                stable_id="ENSE{:011d}".format(m), stable_id_version=1, assembly=self.assembly,
                loc_start=1000 + 100 * order, loc_end=1050 + 100 * order, loc_strand=1, loc_region="13",
                loc_checksum=checksum("EL", m), exon_checksum=checksum("EC", m),
                sequence=self.sequence(bases), session=self.session)
            ExonTranscript.objects.create(transcript=transcript, exon=exon, exon_order=order, session=self.session)
        return transcript
