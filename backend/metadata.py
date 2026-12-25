"""Metadata cleaning, artist extraction, and genre classification for Disklavier libraries."""

from __future__ import annotations

import re
from typing import Dict, List, Tuple

GENRE_DEFINITIONS: List[Dict[str, str]] = [
    {"id": "holiday", "name": "Holiday & Christmas", "color": "#b91c1c", "accent": "#f87171"},
    {"id": "classical", "name": "Classical", "color": "#4338ca", "accent": "#818cf8"},
    {"id": "jazz", "name": "Jazz & Standards", "color": "#0f766e", "accent": "#2dd4bf"},
    {"id": "broadway", "name": "Broadway & Musicals", "color": "#9333ea", "accent": "#c084fc"},
    {"id": "pop", "name": "Pop & Contemporary", "color": "#db2777", "accent": "#f472b6"},
    {"id": "rock_oldies", "name": "Classic Rock & Oldies", "color": "#d97706", "accent": "#fbbf24"},
    {"id": "film_disney", "name": "Film & Disney", "color": "#0284c7", "accent": "#38bdf8"},
    {"id": "new_age", "name": "New Age & Relaxing", "color": "#059669", "accent": "#34d399"},
    {"id": "country_folk", "name": "Country & Folk", "color": "#b45309", "accent": "#fb923c"},
    {"id": "family", "name": "Family & Recordings", "color": "#be123c", "accent": "#fda4af"},
    {"id": "piano_solo", "name": "Piano Solo & Easy Listening", "color": "#334155", "accent": "#94a3b8"},
]

GENRE_MAP = {g["id"]: g for g in GENRE_DEFINITIONS}

KNOWN_ARTISTS: Dict[str, Tuple[str, str]] = {
    # Canonical artist -> (Canonical display name, primary genre_id)
    "beatles": ("The Beatles", "rock_oldies"),
    "the beatles": ("The Beatles", "rock_oldies"),
    "beatlemania": ("The Beatles", "rock_oldies"),
    "adele": ("Adele", "pop"),
    "alicia keys": ("Alicia Keys", "pop"),
    "abba": ("ABBA", "pop"),
    "elton john": ("Elton John", "pop"),
    "billy joel": ("Billy Joel", "rock_oldies"),
    "barry manilow": ("Barry Manilow", "pop"),
    "norah jones": ("Norah Jones", "jazz"),
    "andrea bocelli": ("Andrea Bocelli", "classical"),
    "andrew lloyd webber": ("Andrew Lloyd Webber", "broadway"),
    "floyd cramer": ("Floyd Cramer", "country_folk"),
    "al jolson": ("Al Jolson", "jazz"),
    "bon iver": ("Bon Iver", "pop"),
    "vikingur olafsson": ("Vikingur Olafsson", "classical"),
    "chopin": ("Frederic Chopin", "classical"),
    "frederic chopin": ("Frederic Chopin", "classical"),
    "f. chopin": ("Frederic Chopin", "classical"),
    "beethoven": ("Ludwig van Beethoven", "classical"),
    "ludwig van beethoven": ("Ludwig van Beethoven", "classical"),
    "l.v. beethoven": ("Ludwig van Beethoven", "classical"),
    "mozart": ("Wolfgang Amadeus Mozart", "classical"),
    "w.a. mozart": ("Wolfgang Amadeus Mozart", "classical"),
    "bach": ("Johann Sebastian Bach", "classical"),
    "j.s. bach": ("Johann Sebastian Bach", "classical"),
    "debussy": ("Claude Debussy", "classical"),
    "claude debussy": ("Claude Debussy", "classical"),
    "rachmaninoff": ("Sergei Rachmaninoff", "classical"),
    "rachmaninov": ("Sergei Rachmaninoff", "classical"),
    "schubert": ("Franz Schubert", "classical"),
    "f.p. schubert": ("Franz Schubert", "classical"),
    "liszt": ("Franz Liszt", "classical"),
    "brahms": ("Johannes Brahms", "classical"),
    "tchaikovsky": ("Pyotr Ilyich Tchaikovsky", "classical"),
    "satie": ("Erik Satie", "classical"),
    "erik satie": ("Erik Satie", "classical"),
    "vivaldi": ("Antonio Vivaldi", "classical"),
    "handel": ("George Frideric Handel", "classical"),
    "schumann": ("Robert Schumann", "classical"),
    "mendelssohn": ("Felix Mendelssohn", "classical"),
    "ravel": ("Maurice Ravel", "classical"),
    "prokofiev": ("Sergei Prokofiev", "classical"),
    "haydn": ("Joseph Haydn", "classical"),
    "gershwin": ("George Gershwin", "jazz"),
    "george gershwin": ("George Gershwin", "jazz"),
    "cole porter": ("Cole Porter", "jazz"),
    "duke ellington": ("Duke Ellington", "jazz"),
    "bill evans": ("Bill Evans", "jazz"),
    "oscar peterson": ("Oscar Peterson", "jazz"),
    "dave brubeck": ("Dave Brubeck", "jazz"),
    "frank sinatra": ("Frank Sinatra", "jazz"),
    "nat king cole": ("Nat King Cole", "jazz"),
    "tony bennett": ("Tony Bennett", "jazz"),
    "scott joplin": ("Scott Joplin", "jazz"),
    "george winston": ("George Winston", "new_age"),
    "yiruma": ("Yiruma", "new_age"),
    "ludovico einaudi": ("Ludovico Einaudi", "new_age"),
    "einaudi": ("Ludovico Einaudi", "new_age"),
    "jim brickman": ("Jim Brickman", "new_age"),
    "david lanz": ("David Lanz", "new_age"),
    "yanni": ("Yanni", "new_age"),
    "richard clayderman": ("Richard Clayderman", "new_age"),
    "coldplay": ("Coldplay", "pop"),
    "ed sheeran": ("Ed Sheeran", "pop"),
    "taylor swift": ("Taylor Swift", "pop"),
    "john legend": ("John Legend", "pop"),
    "celine dion": ("Celine Dion", "pop"),
    "whitney houston": ("Whitney Houston", "pop"),
    "carpenters": ("The Carpenters", "pop"),
    "the carpenters": ("The Carpenters", "pop"),
    "elvis presley": ("Elvis Presley", "rock_oldies"),
    "elvis": ("Elvis Presley", "rock_oldies"),
    "queen": ("Queen", "rock_oldies"),
    "eagles": ("Eagles", "rock_oldies"),
    "simon & garfunkel": ("Simon & Garfunkel", "rock_oldies"),
    "simon and garfunkel": ("Simon & Garfunkel", "rock_oldies"),
    "stevie wonder": ("Stevie Wonder", "pop"),
    "ray charles": ("Ray Charles", "jazz"),
    "beach boys": ("The Beach Boys", "rock_oldies"),
    "the beach boys": ("The Beach Boys", "rock_oldies"),
    "rolling stones": ("The Rolling Stones", "rock_oldies"),
    "fleetwood mac": ("Fleetwood Mac", "rock_oldies"),
    "john williams": ("John Williams", "film_disney"),
    "hans zimmer": ("Hans Zimmer", "film_disney"),
    "henry mancini": ("Henry Mancini", "film_disney"),
    "burt bacharach": ("Burt Bacharach", "pop"),
    "rodgers & hammerstein": ("Rodgers & Hammerstein", "broadway"),
    "stephen sondheim": ("Stephen Sondheim", "broadway"),
    "irving berlin": ("Irving Berlin", "jazz"),
    "jerry lee lewis": ("Jerry Lee Lewis", "rock_oldies"),
    "johnny cash": ("Johnny Cash", "country_folk"),
    "willie nelson": ("Willie Nelson", "country_folk"),
    "john denver": ("John Denver", "country_folk"),
    "james taylor": ("James Taylor", "country_folk"),
    "carole king": ("Carole King", "rock_oldies"),
    "neil diamond": ("Neil Diamond", "rock_oldies"),
    "barbra streisand": ("Barbra Streisand", "broadway"),
    "michael buble": ("Michael Buble", "jazz"),
    "diana krall": ("Diana Krall", "jazz"),
    "harry connick": ("Harry Connick Jr.", "jazz"),
    "piano guys": ("The Piano Guys", "pop"),
    "the piano guys": ("The Piano Guys", "pop"),
    "max richter": ("Max Richter", "new_age"),
    "nils frahm": ("Nils Frahm", "new_age"),
    "olafur arnalds": ("Olafur Arnalds", "new_age"),
    "riopy": ("RIOPY", "new_age"),
    "joep beving": ("Joep Beving", "new_age"),
    "alexis ffrench": ("Alexis Ffrench", "new_age"),
    "yann tiersen": ("Yann Tiersen", "film_disney"),
    "chilly gonzales": ("Chilly Gonzales", "new_age"),
    "ian wong": ("Ian Wong", "new_age"),
    "frozen silence": ("Frozen Silence", "new_age"),
    "david nevue": ("David Nevue", "new_age"),
    "kevin kern": ("Kevin Kern", "new_age"),
    "joe hisaishi": ("Joe Hisaishi", "film_disney"),
    "nobuo uematsu": ("Nobuo Uematsu", "film_disney"),
    "vangelis": ("Vangelis", "film_disney"),
    "vince guaraldi": ("Vince Guaraldi", "jazz"),
    "vince guaraldi trio": ("Vince Guaraldi", "jazz"),
    "keith jarrett": ("Keith Jarrett", "jazz"),
    "ahmad jamal": ("Ahmad Jamal", "jazz"),
    "chucho valdes": ("Chucho Valdes", "jazz"),
    "thelonious monk": ("Thelonious Monk", "jazz"),
    "herbie hancock": ("Herbie Hancock", "jazz"),
    "chick corea": ("Chick Corea", "jazz"),
    "brad mehldau": ("Brad Mehldau", "jazz"),
    "erroll garner": ("Erroll Garner", "jazz"),
    "miles davis": ("Miles Davis", "jazz"),
    "ella fitzgerald": ("Ella Fitzgerald", "jazz"),
    "louis armstrong": ("Louis Armstrong", "jazz"),
    "ben folds": ("Ben Folds", "pop"),
    "ben folds five": ("Ben Folds", "pop"),
    "keane": ("Keane", "pop"),
    "chris martin": ("Coldplay", "pop"),
    "phil collins": ("Phil Collins", "rock_oldies"),
    "radiohead": ("Radiohead", "rock_oldies"),
    "john lennon": ("John Lennon", "rock_oldies"),
    "paul mccartney": ("Paul McCartney", "rock_oldies"),
    "bangles": ("The Bangles", "rock_oldies"),
    "the bangles": ("The Bangles", "rock_oldies"),
    "bruno mars": ("Bruno Mars", "pop"),
    "billie eilish": ("Billie Eilish", "pop"),
    "lady gaga": ("Lady Gaga", "pop"),
    "john mayer": ("John Mayer", "pop"),
    "sara bareilles": ("Sara Bareilles", "pop"),
    "vanessa carlton": ("Vanessa Carlton", "pop"),
    "sarah mclachlan": ("Sarah McLachlan", "pop"),
    "evgeny kissin": ("Evgeny Kissin", "classical"),
    "lang lang": ("Lang Lang", "classical"),
    "yuja wang": ("Yuja Wang", "classical"),
    "martha argerich": ("Martha Argerich", "classical"),
    "glenn gould": ("Glenn Gould", "classical"),
    "vladimir horowitz": ("Vladimir Horowitz", "classical"),
    "frederico colli": ("Federico Colli", "classical"),
    "federico colli": ("Federico Colli", "classical"),
    "pentatonix": ("Pentatonix", "holiday"),
    "mariah carey": ("Mariah Carey", "pop"),
    "bing crosby": ("Bing Crosby", "holiday"),
    "mannheim steamroller": ("Mannheim Steamroller", "holiday"),
    "trans-siberian orchestra": ("Trans-Siberian Orchestra", "holiday"),
}

GENRE_KEYWORDS: List[Tuple[str, List[str]]] = [
    ("holiday", [
        "christmas", "xmas", "holiday", "noel", "santa", "jingle", "silent night",
        "o holy night", "winter wonderland", "sleigh", "carol", "yuletide", "nutcracker",
        "frosty", "rudolph", "white christmas", "manger", "bethlehem", "sacred", "hymn",
        "gospel", "ave maria", "hallelujah", "joy to the world", "deck the halls",
        "silver bells", "let it snow", "chestnuts", "feliz navidad", "hanukkah",
        "seasons greetings", "tis the season", "advent", "carol of the bells",
        "o come all ye", "o come, all ye", "hark the herald", "hark! the herald",
        "we wish you a merry", "angels we have heard", "god rest ye", "what child is this",
        "little drummer", "first noel", "it came upon", "o little town", "auld lang syne",
        "charlie brown christmas", "linus and lucy", "christmas time is here", "o tannenbaum",
        "greensleeves", "o christmas tree", "we three kings", "good king wenceslas",
        "do you hear what i hear", "mary did you know", "have yourself a merry",
        "most wonderful time of the year", "rockin around", "holly jolly", "blue christmas",
        "last christmas", "all i want for christmas", "twelve days of christmas",
        "12 days of christmas", "sleigh ride", "walking in a winter", "baby its cold outside",
        "baby it's cold outside", "it's beginning to look a lot like", "merry christmas",
        "happy holidays", "festive", "christmas eve", "winter song",
    ]),
    ("broadway", [
        "broadway", "musical", "showtune", "show tune", "phantom of the opera",
        "les miserables", "les mis", "cats", "wicked", "west side story",
        "sound of music", "42nd street", "fiddler", "my fair lady", "oklahoma",
        "south pacific", "cabaret", "chicago", "hamilton", "mama mia", "mamma mia",
        "evita", "miss saigon", "chorus line", "webber", "sondheim", "rodgers",
        "hammerstein", "bernstein", "theatrical", "stage",
    ]),
    ("film_disney", [
        "disney", "pixar", "movie", "cinema", "film", "soundtrack", "theme from",
        "star wars", "harry potter", "titanic", "jurassic", "lord of the rings",
        "frozen", "lion king", "aladdin", "beauty and the beast", "little mermaid",
        "cinderella", "toy story", "up theme", "la la land", "godfather", "james bond",
        "007", "schindler", "amelie", "interstellar", "inception", "ghibli", "miyazaki",
        "studio ghibli", "hollywood", "oscar", "academy award", "motion picture",
        "anime", "video game", "zelda", "final fantasy", "minecraft", "pirates of the caribbean",
        "howl's moving castle", "spirited away", "totoro", "forrest gump", "comptine",
        "game of thrones", "stranger things", "mister rogers", "mr rogers", "mr. rogers",
        "won't you be my neighbor", "rainbow connection", "muppets", "sesame street",
        "tv theme", "ost", "movie theme", "peanuts",
    ]),
    ("jazz", [
        "jazz", "swing", "blues", "ragtime", "boogie", "bebop", "bossa", "samba",
        "lounge", "cocktail", "standards", "great american songbook", "big band",
        "sinatra", "gershwin", "ellington", "brubeck", "peterson", "evans", "joplin",
        "take five", "autumn leaves", "misty", "fly me to the moon", "blue moon",
        "summertime", "all the things you are", "round midnight", "as time goes by",
        "unforgettable", "stardust", "lullaby of birdland", "contemporary jazz",
        "smooth jazz", "stride", "improvisation", "ballad",
    ]),
    ("classical", [
        "classical", "classics", "sonata", "concerto", "prelude", "nocturne", "etude",
        "waltz", "valse", "mazurka", "polonaise", "impromptu", "rhapsody", "symphony",
        "fugue", "toccata", "invention", "bagatelle", "arabesque", "clair de lune",
        "gymnopedie", "gnossienne", "canon in d", "pachelbel", "fur elise", "moonlight",
        "pathetique", "op.", "opus", "bwv", "k.", "hob.", "d.", "aria", "arias",
        "opera", "italian art", "baroque", "romantic", "chamber", "chopin", "beethoven",
        "mozart", "bach", "debussy", "rachmaninoff", "schubert", "liszt", "brahms",
        "tchaikovsky", "satie", "vivaldi", "handel", "schumann", "mendelssohn", "ravel",
        "haydn", "prokofiev", "scarlatti", "albeniz", "granados", "grieg", "dvorak",
    ]),
    ("rock_oldies", [
        "50s", "50's", "60s", "60's", "70s", "70's", "80s", "80's", "oldies",
        "classic rock", "rock and roll", "rock & roll", "rock around", "motown",
        "beatles", "beatlemania", "elvis", "queen", "eagles", "billy joel",
        "rolling stones", "beach boys", "fleetwood mac", "led zeppelin", "pink floyd",
        "bohemian rhapsody", "hotel california", "stairway", "yesterday", "let it be",
        "hey jude", "imagine", "piano man", "good vibrations", "california dreamin",
        "doo wop", "jukebox", "golden oldies",
    ]),
    ("pop", [
        "pop", "top 40", "hits", "contemporary", "adele", "alicia keys", "abba",
        "elton john", "barry manilow", "coldplay", "ed sheeran", "taylor swift",
        "john legend", "celine dion", "whitney houston", "carpenters", "stevie wonder",
        "bon iver", "piano guys", "billboard", "chart", "90s", "90's", "2000s",
        "modern", "love songs", "ballads", "romantic hits",
    ]),
    ("new_age", [
        "new age", "relaxing", "relaxation", "ambient", "meditation", "spa",
        "sleep", "lullaby", "lullabies", "peaceful", "tranquil", "calm", "zen",
        "winston", "yiruma", "einaudi", "brickman", "lanz", "yanni", "clayderman",
        "river flows in you", "nuvole bianche", "kiss the rain", "solitude",
        "reflections", "whisper", "twilight", "evening", "sunset", "moonlight mood",
        "neoclassical", "neo-classical", "modern classical", "minimalist", "peaceful piano",
        "nils frahm", "max richter", "olafur arnalds", "riopy", "joep beving", "alexis ffrench",
    ]),
    ("country_folk", [
        "country", "folk", "americana", "bluegrass", "western", "nashville",
        "floyd cramer", "johnny cash", "willie nelson", "john denver", "james taylor",
        "patsy cline", "dolly parton", "hank williams", "irish", "celtic", "scottish",
        "traditional", "americana", "campfire",
    ]),
]

JUNK_COMMENT_PATTERNS = re.compile(
    r"^(floppy|cd|usb|midi|smf\d*|other|ps|pspa|demo|test|\d+|none|n/a|unknown|yamaha.*)$",
    re.IGNORECASE,
)


def clean_display_title(raw: str, filename: str = "") -> str:
    """Clean raw Disklavier title strings into crisp display titles."""
    t = (raw or "").strip()
    if not t and filename:
        t = re.sub(r"\.(mid|midi|fil|esx|wav|mp3)$", "", filename, flags=re.IGNORECASE)
        t = re.sub(r"^\d{1,3}[\s._-]+", "", t)
        t = t.replace("_", " ")
    # Remove leading slashes from network/user paths
    t = t.lstrip("/")
    # Remove trailing -ym4 / -ym3 markers
    t = re.sub(r"\s*[-_]ym\d+$", "", t, flags=re.IGNORECASE)
    # Remove trailing .mid/.midi
    t = re.sub(r"\.(mid|midi)$", "", t, flags=re.IGNORECASE)
    # Collapse excessive spaces (PianoSoft often pads titles with 5-15 spaces)
    t = re.sub(r"\s{2,}", " ", t).strip()
    # Strip wrapping quotes if entire string is quoted
    if len(t) >= 2 and t[0] == '"' and t[-1] == '"':
        t = t[1:-1].strip()
    return t or "Untitled"


def clean_album_title(raw: str) -> str:
    t = (raw or "").strip().lstrip("/")
    t = re.sub(r"\s{2,}", " ", t).strip()
    return t or "Untitled Album"


def canonicalize_artist(raw: str) -> str:
    s = (raw or "").strip()
    s = re.sub(r"\s*[-_]ym\d+$", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s{2,}", " ", s).strip(" -/|:")
    if not s or len(s) < 2:
        return ""
    low = s.lower()
    if low in KNOWN_ARTISTS:
        return KNOWN_ARTISTS[low][0]
    # Check if ends with common junk words
    if JUNK_COMMENT_PATTERNS.match(s):
        return ""
    return s


def extract_artist_from_album(album_title: str) -> str:
    """Infer artist from album names like 'Adele Playlist', 'Beatles Selections Vol 1', 'PD 1003 - Floyd Cramer'."""
    t = clean_album_title(album_title)
    low = t.lower()

    # Check known artists directly inside album title
    for key, (canon, _) in sorted(KNOWN_ARTISTS.items(), key=lambda kv: -len(kv[0])):
        if re.search(r"\b" + re.escape(key) + r"\b", low):
            return canon

    # Pattern: "<Name> Selections..." / "<Name> Playlist" / "<Name> Arias" / "<Name> Favorites"
    m = re.match(
        r"^([A-Za-z][A-Za-z\s.&']{2,35}?)\s+(?:Selections?|Playlist|Arias|Favorites?|Collection|Hits|Songs|Classics|Vol\.?\s*\d+)",
        t,
        re.IGNORECASE,
    )
    if m:
        candidate = m.group(1).strip()
        # Reject generic album starters
        generic = {
            "sample", "best", "best of", "assorted", "miscellaneous", "piano", "favorite",
            "christmas", "holiday", "jazz", "classical", "broadway", "pop", "rock",
            "country", "disney", "movie", "film", "romantic", "love", "easy", "soft",
            "50s", "60s", "70s", "80s", "90s", "50's", "60's", "70's", "80's", "90's",
            "top", "great", "golden", "new age", "contemporary", "sacred", "wedding",
            "dinner", "cocktail", "italian", "french", "irish", "american", "modern",
            "music", "my", "our", "all", "new", "old", "the", "a",
        }
        if candidate.lower() not in generic and not re.match(r"^\d+('?s)?$", candidate):
            return canonicalize_artist(candidate)

    return ""


def parse_song_title_and_artist(
    raw_title: str,
    raw_comment: str,
    raw_subtitle: str,
    album_title: str,
    filename: str = "",
) -> Tuple[str, str]:
    """Return (display_title, artist) cleanly parsed from Disklavier song fields."""
    title = clean_display_title(raw_title, filename)
    artist = ""

    # 1. Comment field often stores the artist/composer cleanly on PianoSoft / playlists
    cmnt = (raw_comment or "").strip()
    if cmnt and not JUNK_COMMENT_PATTERNS.match(cmnt) and len(cmnt) <= 60:
        # Ignore comments that look like file paths or long sentences
        if "/" not in cmnt and "\\" not in cmnt and len(cmnt.split()) <= 7:
            artist = canonicalize_artist(cmnt)

    # 2. Check for "Title - Artist" or "Title / Artist" in title
    if " - " in title:
        parts = [p.strip() for p in title.split(" - ") if p.strip()]
        if len(parts) >= 2:
            # Handle "Caruso - Andrea Bocelli - Italian" -> title="Caruso", artist="Andrea Bocelli"
            # Handle "At the Janoshida Fairground - Vikingur Olafsson" -> title, artist
            cand_artist = parts[1]
            # Avoid treating "PD 2004 - Beatlemania" or "Part 1" or "Op. 90" as artist
            if not re.match(r"^(part|vol|no\.?|op\.?|book|act|scene|mvmt|movement|\d+)", cand_artist, re.IGNORECASE):
                parsed = canonicalize_artist(cand_artist)
                if parsed:
                    if not artist:
                        artist = parsed
                    title = parts[0]
    elif " / " in title:
        parts = [p.strip() for p in title.split(" / ") if p.strip()]
        if len(parts) == 2 and len(parts[1]) <= 45:
            parsed = canonicalize_artist(parts[1])
            if parsed and not artist:
                artist = parsed
                title = parts[0]

    # 3. Check subtitle if it doesn't look like a filename or duplicate of title
    if not artist and raw_subtitle:
        sub = clean_display_title(raw_subtitle)
        if (
            sub
            and sub.lower() != title.lower()
            and not sub.lower().endswith(".mid")
            and not sub.startswith("http")
            and len(sub) <= 45
            and not JUNK_COMMENT_PATTERNS.match(sub)
            and "/" not in sub
        ):
            # Only trust subtitle as artist if it matches a known artist
            if sub.lower() in KNOWN_ARTISTS:
                artist = KNOWN_ARTISTS[sub.lower()][0]

    # 4. Fallback to album-inferred artist
    if not artist and album_title:
        artist = extract_artist_from_album(album_title)

    # 5. Last resort: check if a known artist name appears inside the title itself
    if not artist:
        low_t = title.lower()
        for key, (canon, _) in sorted(KNOWN_ARTISTS.items(), key=lambda kv: -len(kv[0])):
            if len(key) >= 5 and re.search(r"\b" + re.escape(key) + r"\b", low_t):
                artist = canon
                break

    return title, artist


def map_external_genre(external_genre: str) -> str:
    """Map Apple Music / iTunes primaryGenreName to a Disklavier Studio genre_id."""
    g = (external_genre or "").strip().lower()
    if not g:
        return ""
    if any(k in g for k in ("holiday", "christmas", "christian", "gospel", "sacred", "seasonal")):
        return "holiday"
    if any(k in g for k in ("classical", "opera", "baroque", "romantic", "chamber")):
        return "classical"
    if any(k in g for k in ("jazz", "blues", "swing", "big band", "vocal jazz", "ragtime")):
        return "jazz"
    if any(k in g for k in ("broadway", "musical", "showtune", "stage")):
        return "broadway"
    if any(k in g for k in ("soundtrack", "disney", "anime", "children", "tv", "film", "cinema", "video game")):
        return "film_disney"
    if any(k in g for k in ("new age", "ambient", "relaxation", "meditation", "easy listening", "instrumental")):
        return "new_age"
    if any(k in g for k in ("country", "folk", "americana", "bluegrass", "singer/songwriter", "celtic")):
        return "country_folk"
    if any(k in g for k in ("classic rock", "rock", "oldies", "alternative", "indie", "punk", "metal", "motown", "soul")):
        return "rock_oldies"
    if any(k in g for k in ("pop", "r&b", "hip-hop", "dance", "electronic", "adult contemporary", "vocal")):
        return "pop"
    return ""


def classify_genres(
    raw_genre: str,
    title: str,
    artist: str,
    album_title: str,
    source: str,
    your_record: bool = False,
    extra_text: str = "",
    external_genre: str = "",
) -> List[str]:
    """Return ordered list of genre IDs (always at least 1)."""
    genres: List[str] = []

    def add(gid: str) -> None:
        if gid in GENRE_MAP and gid not in genres:
            genres.append(gid)

    # Family recordings check
    family_blob = f"{album_title} {title}".lower()
    if your_record or any(k in family_blob for k in ("my recording", "family recording", "home recording")):
        add("family")

    # Holiday takes top priority when the song itself is clearly a holiday/Christmas piece
    # (so e.g. Vince Guaraldi's "Christmas Time Is Here" lands in Holiday first AND Jazz second)
    title_album_blob = f" {raw_genre or ''} {album_title or ''} {title or ''} {extra_text or ''} ".lower()
    ext_gid = map_external_genre(external_genre)
    if ext_gid == "holiday":
        add("holiday")
    else:
        for kw in GENRE_KEYWORDS[0][1]:  # holiday keywords
            if len(kw) <= 3:
                if re.search(r"\b" + re.escape(kw) + r"\b", title_album_blob):
                    add("holiday")
                    break
            elif kw in title_album_blob:
                add("holiday")
                break

    # Known artist primary genre
    if artist:
        low_a = artist.lower()
        for key, (_, gid) in sorted(KNOWN_ARTISTS.items(), key=lambda kv: -len(kv[0])):
            if key == low_a or re.search(r"\b" + re.escape(key) + r"\b", low_a):
                add(gid)
                break

    # External catalog genre (e.g. Apple Music / iTunes primaryGenreName)
    if ext_gid:
        add(ext_gid)

    # Keyword scan across raw_genre + album + title + artist + extra_text (YouTube tags/description/filename)
    blob = f" {raw_genre or ''} {album_title or ''} {title or ''} {artist or ''} {extra_text or ''} ".lower()
    for gid, keywords in GENRE_KEYWORDS:
        for kw in keywords:
            if len(kw) <= 3:
                if re.search(r"\b" + re.escape(kw) + r"\b", blob):
                    add(gid)
                    break
            elif kw in blob:
                add(gid)
                break

    if not genres:
        add("piano_solo")

    return genres


def normalize_search_text(text: str) -> str:
    """Lowercase ASCII-friendly normalized search string."""
    if not text:
        return ""
    s = text.lower()
    s = re.sub(r"['’`]", "", s)
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s
