"""The recordings joe's transcription is scored on.

They run from one player to an orchestra, in four sizes. Every recording may be
copied and shared, under the licence its piece names. None of them is
committed, nor any score: they are fetched into `Data/Evaluation/`, which git
ignores, and checked against the sums here.

When each note of a score falls in its recording is either published, by the
Hauptstimme dataset or in MusicNet's labels, or worked out by
`evaluation/align.py` and kept in `evaluation/timings/`. The pieces `HELD_OUT`
names are scored only when asked for, so that joe is never set on them.
"""

from urllib.parse import quote

from evaluation.piece import LARGE, MEDIUM, SMALL, SOLO, Piece, Source
from Modules.Sections import BRASS, STRINGS, WOODWINDS

# The orchestral scores and their timings are OpenScore's, from Hauptstimme.
HAUPTSTIMME = ("https://raw.githubusercontent.com/MarkGotham/Hauptstimme/"
               "9309b15c44b8e1e8c5ebce5b88173a16f72dd243/data/")
QUARTETS = ("https://raw.githubusercontent.com/OpenScore/StringQuartets/"
            "2614b0b2958dd1ce3f52e172a43e5f4d0e29570f/scores/")
LIEDER = ("https://raw.githubusercontent.com/OpenScore/Lieder/"
          "38c5db510224d9facdc4b08d741fc788cfb58ea8/scores/")
BACH_VIOLIN = ("https://raw.githubusercontent.com/salu133445/bach-violin-dataset/"
               "36d687439af24112722e9f0832dfe2157280883c/bach-violin/")
MUTOPIA = "https://www.mutopiaproject.org/ftp/"
MUSICNET = "https://zenodo.org/api/records/5120004/files/musicnet_midis.tar.gz/content"
MUSICNET_SUM = "943cc47731ec5f397bd6fbab4dff78342472890cd484bd30ffb2e16047eef908"
# MusicNet's labels of when each note begins in its recordings, CC BY 4.0: lined up by
# time warping and checked by musicians. Zenodo keeps them only inside the 11 GB archive
# of every recording, so they are fetched from a copy of it at a fixed commit.
MUSICNET_LABELS = ("https://huggingface.co/datasets/DreamyWanderer/MusicNet/resolve/"
                   "15078b3037afe83bdcacb9cea14232e4debffd2b/data/")
COMMONS = "https://upload.wikimedia.org/wikipedia/commons/"
MUSOPEN = "https://archive.org/download/MusopenCollectionAsFlac/"
MUSOPEN_BYTES = 3_500_000  # fetched of each of its recordings: some two and a half minutes


def _hauptstimme(path: str, score: str, timing: str) -> dict:
    """A score and its timing, by their sums."""
    return {"score": Source(f"{HAUPTSTIMME}{path}.mxl", score),
            "timing": Source(f"{HAUPTSTIMME}{path}_alignment.csv", timing)}


def _musicnet(member: str) -> Source:
    return Source(MUSICNET, MUSICNET_SUM, f"musicnet_midis/{member}")


def _musicnet_labels(path: str, sum: str) -> dict:
    """A published timing that is MusicNet's labels of a recording, by their sum."""
    return {"timing": Source(MUSICNET_LABELS + path, sum), "labels": True}


def _musopen(path: str, sum: str) -> dict:
    return {"recording": Source(MUSOPEN + path, sum, first=MUSOPEN_BYTES), "licence": "public domain",
            "page": "https://archive.org/details/MusopenCollectionAsFlac"}


def _commons(folder: str, file: str, sum: str, licence: str) -> dict:
    return {"recording": Source(f"{COMMONS}{folder}/{quote(file)}", sum), "licence": licence,
            "page": f"https://commons.wikimedia.org/wiki/File:{quote(file)}"}


ALONE = [
    Piece(name="bach-violin", title="Bach, Violin Partita 1, Tempo di Borea", size=SOLO, by="John Garner, violin",
          recording=Source(f"{BACH_VIOLIN}audio/john-garner/john-garner_bwv1002_mov7.mp3",
                           "760ef77b51e72c95024652e89076846e37ae7f5d99302533a6fea13485f74b15"),
          licence="CC BY 3.0", page="https://github.com/salu133445/bach-violin-dataset",
          score=Source(f"{BACH_VIOLIN}scores/bwv1002/bwv1002_mov7.mxl",
                       "a187c6c981fcd18718f3d2c871493ab766d62841d72eb2fc5606a7b8ff845bbe"),
          imslp="Violin Partita No.1 in B minor, BWV 1002 (Bach, Johann Sebastian)",
          order=((0, 80), (0, 80), (80, 272))),
    Piece(name="chopin-mazurka", title="Chopin, Mazurka Op. 6 No. 2", size=SOLO, by="Christoph Zbinden, piano",
          **_commons("7/71", "IMSLP365197-PMLP02286-Mazurka_cis-moll_Op_6_Nr_2.ogg",
                     "3350beed77b97768df30da12f14b43d74f8cee4d7bf4dd702cc0f1491517240a", "CC BY 4.0"),
          score="chopin/mazurka06-2", imslp="Mazurkas, Op.6 (Chopin, Frédéric)",
          parts=(("Right hand", ""), ("Left hand", "")), order=((0, 47), (23, 95), (47, 216)), players="piano"),
    Piece(name="bach-flute", title="Bach, Flute Partita, Bourrée", size=SOLO, by="Scott Goff, flute",
          **_commons("e/ec", "Bach_-_Partita_For_Solo_Flute_-_Modern_Flute_-_4._Bouree.ogg",
                     "a3ceead5dbda05683e112b472165d94ef6a3e20129665f038badd737e1cd3ea7", "CC BY-SA 2.0"),
          score=Source(f"{MUTOPIA}BachJS/BWV1013/bwv1013/bwv1013-mids.zip",
                       "87923df54ebb8fad2782fba4146ee3c731f9cfe2a522af26e1ed07ab074f022e", "bwv1013-3.mid"),
          imslp="Partita in A minor, BWV 1013 (Bach, Johann Sebastian)",
          parts=(("Flute", WOODWINDS),), rests=1.5),
    Piece(name="bach-organ", title="Bach, Toccata and Fugue in D minor", size=SOLO, by="Norbert Schenk, organ",
          **_commons("4/4d", "Bach,_Toccata_und_Fuge_d-moll_BWV_565,_Norbert_Schenk.mp3",
                     "6f1072a28933fb0cc2efe50cb20606c4c1dd9dde4fe4d69f1a09bc5a4c49f972", "CC BY 4.0"),
          score=Source(f"{MUTOPIA}BachJS/BWV565/ToccataFugue/ToccataFugue.mid",
                       "1aabd00967aded08d6633482c211af46f679d97f01cfeaca43c83a59dfeeeb6b"),
          imslp="Toccata and Fugue in D minor, BWV 565 (Bach, Johann Sebastian)",
          parts=(("Right hand", ""), ("Left hand", ""), ("Pedals", "")), players="organ"),
    Piece(name="schubert-sonata", title="Schubert, Piano Sonata D. 958, minuet", size=SOLO, by="a pianist, for Musopen",
          **_musopen("Schubert_SonataInCMinorD.958/FranzSchubert-SonataInCMinorD.958-03-MenuettoAllegro.mp3",
                     "04eaa281f71c120ff7e67c1282bf632fb6dd43cf9e0f2fb14e2b04dc833ee909"),
          score=_musicnet("Schubert/1759_d958-3.mid"),
          **_musicnet_labels("test/1759.csv", "8f99b8edf90cfb2e6f78d7cdbfd1e83113c49d29649c4b7b48d4c45484bdbea2"),
          delay=-0.025, imslp="Piano Sonata in C minor, D.958 (Schubert, Franz)",
          parts=(("Right hand", ""), ("Left hand", "")), players="piano"),
]

UNDER_EIGHT = [
    Piece(name="haydn-quartet", title="Haydn, Lark Quartet, first movement", size=SMALL,
          by="a string quartet, for Musopen",
          **_musopen("Haydn_StringQuartetInDMajorOp.64/"
                     "JosephHaydn-StringQuartetInDOp.645H363Lark-01-AllegroModerato.mp3",
                     "e960fa03bd16501f9d04050b5d864a6fb2ec7d1d4f375e3b206db74d112e9f75"),
          score=Source(QUARTETS + "Haydn,_Joseph/String_Quartet_in_D_major,_Hob.III63,_Op.64_No.5/sq7284122.mxl",
                       "a4196f61627eef924ab6d591eedd787e5fde409e3a5bd6328a34012c6859f33a"),
          imslp="String Quartet in D major, Hob.III:63 (Haydn, Joseph)"),
    Piece(name="cambini-quintet", title="Cambini, Wind Quintet 3, finale", size=SMALL,
          by="Soni Ventorum: flute, oboe, clarinet, horn and bassoon",
          **_commons("c/cd", "Cambini_-_Quintet3-mov3.ogg",
                     "0ed52cb5a911e315b534c618c703c87f88535dd6103b046b5f5740e48ffc92ca", "CC BY-SA 2.0"),
          score=_musicnet("Cambini/2083_quint3f3.mid"),
          imslp="3 Wind Quintets (Cambini, Giuseppe Maria)", rests=3),
    Piece(name="schubert-erlkonig", title="Schubert, Erlkönig", size=SMALL,
          by="Eula Beal, contralto, and Marguerite Campbell, piano",
          **_commons("2/22", "Schubert_-_Erlkönig_(Beal,_Campbell).flac",
                     "c930b47b6f9f8bf804c07b9437f127f6273d96e0258bf69e4df6ea3908df27ec", "public domain"),
          score=Source(LIEDER + quote("Schubert,_Franz/_/Der_Erlkönig,_D.328/lc29062370.mxl"),
                       "717c79503465a4babc61bc85907e9c78e86df7ed981972980dd3eaf0989ad190"),
          imslp="Erlkönig, D.328 (Schubert, Franz)",
          parts=(("Voice", ""), ("Right hand", ""), ("Left hand", "")), transposed="M-2"),
    Piece(name="beethoven-sextet", title="Beethoven, Wind Sextet Op. 71, minuet", size=SMALL,
          by="two clarinets, two bassoons and two horns, for Musopen",
          **_commons("2/24", "Ludwig_van_Beethoven_-_wind_sextet_in_e_flat,_op._71_-_iii._menuetto_-_quasi_allegretto.ogg",
                     "a747a1a4e6bfddded039eb352efa94f7323c19bfd1465e6cb89c6fadcdea065b", "public domain"),
          score=_musicnet("Beethoven/2416_lvbsext3.mid"),
          **_musicnet_labels("test/2416.csv", "f41c8b93c5a1312b9d841f2504f0b595e5af45142010c1253bf43ae5f42d5a90"),
          imslp="Wind Sextet in E-flat major, Op.71 (Beethoven, Ludwig van)",
          parts=(("1st clarinet", WOODWINDS), ("2nd clarinet", WOODWINDS), ("1st bassoon", WOODWINDS),
                 ("2nd bassoon", WOODWINDS), ("1st horn", BRASS), ("2nd horn", BRASS))),
]

EIGHT_TO_THIRTY_TWO = [
    Piece(name="bach-brandenburg", title="Bach, Brandenburg Concerto 3, first movement", size=MEDIUM,
          by="Advent Chamber Orchestra",
          **_commons("b/b0", "Bach_-_Brandenburg_Concerto_No._3_-_1._Allegro.ogg",
                     "f10ffea302443edc6d0926e783f77fec354d5e5d2286f3493351db1237c67726", "CC BY-SA 2.0"),
          **_hauptstimme("Bach,_Johann_Sebastian/Brandenburg_Concerto_No.3,_BWV.1048/1/Bach_BWV.1048_1",
                         score="750e8897580a243732415b3d452bf42872b2a52d739007efeb6108f7904b0c8f",
                         timing="6f61eb9acfaa40299b0a8e31053d4e928a6be1d2c9648f003e82a3261cf21bf1"),
          column="83284_tstamp",
          imslp="Brandenburg Concerto No.3 in G major, BWV 1048 (Bach, Johann Sebastian)"),
    Piece(name="beethoven-octet", title="Beethoven, Wind Octet, minuet", size=MEDIUM, by="Soni Ventorum and guests",
          **_commons("6/6a", "Ludwig_van_Beethoven_-_Octet_-_3._Menuetto.ogg",
                     "62b285de4c0140e970a9aa21260a363cda19b477b033fe9ca431ab722ad0d0b2", "CC BY-SA 2.0"),
          score=_musicnet("Beethoven/2506_op103-3.mid"),
          imslp="Wind Octet in E-flat major, Op.103 (Beethoven, Ludwig van)"),
    Piece(name="vivaldi-spring", title="Vivaldi, Spring, first movement", size=MEDIUM,
          by="John Harrison, violin, and the Wichita State University Chamber Players",
          **_commons("f/ff", "Vivaldi_-_Four_Seasons_1_Spring_mvt_1_Allegro_-_John_Harrison_violin.oga",
                     "67ada06f97697196d67ce26c06e5c61700e7b79b0321b7f04571a4eb7435d4d3", "CC BY-SA 4.0"),
          score=Source(f"{MUTOPIA}VivaldiA/O8/spring/spring-mids.zip",
                       "1e3d57ffee2dc77a4d06d777f01633d3726c57221b35661d6093095ca8cef3fd", "spring-score.mid"),
          imslp="Violin Concerto in E major, RV 269 (Vivaldi, Antonio)",
          parts=(("Solo violin", STRINGS), ("Violins 1", STRINGS), ("Violins 2", STRINGS),
                 ("Violas", STRINGS), ("Cellos", STRINGS)), rests=3.5),
    Piece(name="beethoven-octet-iv", title="Beethoven, Wind Octet, finale", size=MEDIUM,
          by="Soni Ventorum and guests",
          **_commons("9/97", "Ludwig_van_Beethoven_-_Octet_-_4._Presto.ogg",
                     "f9372edc62993bfde651a48f99520924df00f7a2b3423a5418488c54186e78ba", "CC BY-SA 2.0"),
          score=_musicnet("Beethoven/2507_op103-4.mid"),
          **_musicnet_labels("train/2507.csv", "8fb73231992b42cd251c6865a45da91c8cf3fe00f73f792c549f14ee6536cd65"),
          delay=-0.024, imslp="Wind Octet in E-flat major, Op.103 (Beethoven, Ludwig van)"),
]

ORCHESTRAS = [
    Piece(name="brahms-4-i", title="Brahms, Symphony 4, first movement", size=LARGE, by="an orchestra, for Musopen",
          **_musopen("Brahms_SymphonyNo.4inEMinor/JohannesBrahms-SymphonyNo.4InEMinorOp.98-01-AllegroNonTroppo.mp3",
                     "104ba4d52f80de910491814903acf6a0f06611e27fae23da9f62e44f0298b9bf"),
          **_hauptstimme("Brahms,_Johannes/Symphony_No.4,_Op.98/1/Brahms_Op.98_1",
                         score="d97637c4b1e9f130a49754c93e8e8fa174d9a474eab64db4978c5af8ea11cb09",
                         timing="c02d9446fb2b3b86aec1cf77c248f9f652b9bbcb898b17cce10926df93117958"),
          column="246966_tstamp", imslp="Symphony No.4, Op.98 (Brahms, Johannes)"),
    Piece(name="brahms-4-iii", title="Brahms, Symphony 4, third movement", size=LARGE, by="an orchestra, for Musopen",
          **_musopen("Brahms_SymphonyNo.4inEMinor/JohannesBrahms-SymphonyNo.4InEMinorOp.98-03-AllegroGiocoso.mp3",
                     "f66bf96c4fb1e920c823e3304d09952fcdc023a5a882da2e6caa6b76bc76e888"),
          **_hauptstimme("Brahms,_Johannes/Symphony_No.4,_Op.98/3/Brahms_Op.98_3",
                         score="bc130f8c3b9245572c96865a404c4f1c3d7c63e5c8554d8fb7a826ffe18ce889",
                         timing="f66b285cd4744cb7a16ea1ecdf5c054077d9028ca7e837ffea0dff03e377837f"),
          column="246968_tstamp", imslp="Symphony No.4, Op.98 (Brahms, Johannes)"),
    Piece(name="brahms-2-iv", title="Brahms, Symphony 2, finale", size=LARGE, by="an orchestra, for Musopen",
          **_musopen("Brahms_SymphonyNo.2inDMajor/JohannesBrahms-SymphonyNo.2InDMajorOp.73-04-AllegroConSpirito.mp3",
                     "bddca37a82e4d1eeda98c9963106f0bf4baeeee5a1f927bd1bf81c1a187ca2aa"),
          **_hauptstimme("Brahms,_Johannes/Symphony_No.2,_Op.73/4/Brahms_Op.73_4",
                         score="9cdfd35659aeaf0068efb3872e114d1d39cf4b2f7f07cdb9f234564f2b12fb5f",
                         timing="cac79e8174542429ce9daf2d86be928935322bf2bf3218fc79c512d8f6febb89"),
          column="246961_tstamp", imslp="Symphony No.2, Op.73 (Brahms, Johannes)"),
    Piece(name="beethoven-3-ii", title="Beethoven, Symphony 3, funeral march", size=LARGE,
          by="an orchestra, for Musopen",
          **_musopen("Beethoven_SymphonyNo.3Eroica/"
                     "LudwigVanBeethoven-SymphonyNo.3InEFlatMajorEroicaOp.55-02-MarciaFunebreAdagioAssai.mp3",
                     "1104f93e8a0449df15d774773f36ce844867073096becb284b1514bab32d1e84"),
          **_hauptstimme("Beethoven,_Ludwig_van/Symphony_No.3,_Op.55/2/Beethoven_Op.55_2",
                         score="35f77448c9d43e8ab5a234186ebd5dd5f9c759e87be61cc42b4604382285fb12",
                         timing="00bc75ffaadacabb34d0af55122a876df5773f974647a6e5d64aef4368d85e2a"),
          column="246971_tstamp", imslp="Symphony No.3, Op.55 (Beethoven, Ludwig van)"),
    Piece(name="beethoven-1-iv", title="Beethoven, Symphony 1, finale", size=LARGE,
          by="the Marine Chamber Orchestra of the United States Marine Band",
          **_commons("b/b8", "Symphony_No._1_in_C_-_IV._Adagio,_Allegro_molto_e_vivace_-_Chamber_Orchestra_-"
                     "_United_States_Marine_Band.opus",
                     "c283323e6cada9b076828d05ed00a64fded32d497884a2844904a00fff36dd9a", "public domain"),
          **_hauptstimme("Beethoven,_Ludwig_van/Symphony_No.1,_Op.21/4/Beethoven_Op.21_4",
                         score="d7ca8281b3c53b71b438a899ddb40b845d5e87a87719f8e3e5b9505a028471f6",
                         timing="7342eb4a7b9fd774c85f3c6ddea1f5f38410e785cf2e2758b547ff54952dbd74"),
          column="589447_tstamp", imslp="Symphony No.1, Op.21 (Beethoven, Ludwig van)"),
]

PIECES = ALONE + UNDER_EIGHT + EIGHT_TO_THIRTY_TWO + ORCHESTRAS

# What the transcription's weights are set on: every other piece says how it
# does on music it was not set on.
SET_ON = {"bach-violin", "chopin-mazurka", "haydn-quartet", "bach-brandenburg", "brahms-4-i", "brahms-4-iii"}

# Music joe has never been set on, and is not to be: each piece has a timing
# joe had no hand in, and none is scored or shown unless `--held-out` asks, so
# no setting of joe's is ever chosen by how it does on them.
HELD_OUT = {"schubert-sonata", "beethoven-sextet", "beethoven-octet-iv", "beethoven-1-iv"}
