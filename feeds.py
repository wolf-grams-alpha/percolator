"""
Feed sources for the DIYB market intel channel.

Each source: (name, url, emoji, enabled)
Run `python bot.py --check` to test which feeds are actually live before
committing to them — publisher RSS URLs move around.
"""

GOOGLE_NEWS = "https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"


def gnews(query):
    return GOOGLE_NEWS.format(q=query.replace(" ", "+").replace('"', "%22"))


FEEDS = [
    # --- Broad news sweep (the workhorse) ---
    ("Starbucks news",        gnews('Starbucks'),                         "📰", True),
    ("Dunkin news",           gnews('"Dunkin"'),                          "📰", True),
    ("Inspire Brands news",   gnews('"Inspire Brands"'),                  "📰", True),

    # --- Targeted product-lifecycle queries (highest value for DIYB) ---
    ("SBUX menu changes",     gnews('Starbucks (menu OR discontinued OR "new drink" OR syrup)'), "🧃", True),
    ("Dunkin menu changes",   gnews('Dunkin (menu OR discontinued OR "new drink")'),             "🧃", True),
    ("SBUX leadership",       gnews('Starbucks (executive OR CEO OR "steps down" OR appointed)'), "👔", True),

    # --- Official corporate channels ---
    ("Starbucks Stories",     "https://stories.starbucks.com/feed/",      "☕", True),
    ("Inspire Brands",        "https://stories.inspirebrands.com/feed/",  "🍩", True),

    # --- SEC filings (SBUX CIK 0000829224) ---
    ("SEC / SBUX",
     "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=0000829224"
     "&type=&dateb=&owner=include&count=20&output=atom",
     "📄", True),

    # --- Trade press ---
    ("Nation's Restaurant News", "https://www.nrn.com/rss.xml",                   "🍽️", True),
    ("Restaurant Business",      "https://www.restaurantbusinessonline.com/rss.xml", "🍽️", True),

    # --- Barista/community leaks. HIGH VOLUME. Off by default. ---
    ("r/starbucksbaristas", "https://www.reddit.com/r/starbucksbaristas/new/.rss", "🗣️", False),
    ("r/starbucks",         "https://www.reddit.com/r/starbucks/new/.rss",         "🗣️", False),
    ("r/DunkinDonuts",      "https://www.reddit.com/r/DunkinDonuts/new/.rss",      "🗣️", False),
]

# Feeds that are NOT already scoped to our companies get keyword-filtered.
# Anything from a Google News query or an official corporate feed passes through.
NEEDS_KEYWORD_FILTER = {
    "Nation's Restaurant News",
    "Restaurant Business",
}

KEYWORDS = [
    "starbucks", "sbux", "dunkin", "dunkin'", "baskin",
    "inspire brands", "roark", "niccol",
]
