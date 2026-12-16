"""Where each outlet kept its articles, era by era, and how to sample them.

The Wayback CDX index returns URLs in urlkey (alphabetical) order and truncates
at the requested limit. A single prefix per outlet therefore does not sample a
year: `thehindu.com/20` queried for 2003 returns only pages from November 2000,
because those sort first, and `indianexpress.com/article/india` returns only the
slugs beginning with digits and "a". Two consequences shape this module.

  * Prefixes are written per era, because Indian outlets changed URL scheme
    roughly every five years. The Hindu used /YYYY/MM/DD/stories/ until 2009 and
    /news/<section>/<slug>/articleN.ece after; querying the modern prefix for
    2003 finds nothing, which is why the pre-2010 panel stayed thin.
  * Each prefix carries a shard template, expanded per cell so that one query
    covers one day, one month or one leading character, and the alphabetical
    truncation falls inside a shard rather than across the whole year.

Every pattern here was written from a shape profile of real CDX output rather
than from the outlets' documentation, and `keep` is matched against path plus
query, since several pre-2010 schemes put the article id in the query string.

Date templates end in {D}: discovery queries the month first (the template with
{D} removed) and splits into days only when that query saturates.

Shard placeholders:
  {Y} four-digit year     {yy} two-digit year    {M} month 01-12
  {mon} jan..dec          {D} day 01-31          {L} one of a-z0-9
  {d} digit 1-9

`capture_filter` says whether to restrict CDX captures to the cell year. Paths
that encode the date already pin the year, and their pages were often archived
years later, so filtering on capture year would discard most of them. Paths that
do not encode a date rely on the filter, and the publication date extracted from
the page then decides which year the story is counted in.
"""

MONTH_ABBR = ["jan", "feb", "mar", "apr", "may", "jun",
              "jul", "aug", "sep", "oct", "nov", "dec"]

SOURCES = {
    "The Hindu": [
        # 2000-2009: one directory per day, stories under /stories/ and the
        # per-page headline indexes (02hdline.htm) alongside them
        dict(years=(2000, 2009), prefix="thehindu.com/{Y}/{M}/{D}",
             shard="days", capture_filter=False,
             keep=r"/\d{4}/\d{2}/\d{2}/stories/[0-9a-z]{8,}\.htm$"),
        dict(years=(2010, 2026), prefix="thehindu.com/news/national/{L}",
             shard="letters", capture_filter=True,
             keep=r"/news/[a-z-]+/(?:[a-z-]+/)?[^/]+/article\d{5,}\.ece$"),
        dict(years=(2010, 2026), prefix="thehindu.com/opinion/{L}",
             shard="letters", capture_filter=True,
             keep=r"/opinion/[a-z-]+/[^/]+/article\d{5,}\.ece$"),
    ],
    "The Telegraph": [
        # /1yyMMDD/asp/<section>/story_N.asp, the leading 1 marking the 2000s;
        # jsp replaced asp around 2007
        dict(years=(2000, 2016), prefix="telegraphindia.com/1{yy}{M}{D}",
             shard="days", capture_filter=False,
             keep=r"/1\d{6}/(?:asp|jsp)/[a-z_]+/story_\d+\.(?:asp|jsp)$"),
    ],
    "Rediff": [
        # pre-2000 the month and day lead the file name; from 2000 the month is
        # a directory and the day leads the file name
        # numeric month-and-day names only in the first years: by 1998 the
        # month is a directory (/news/1998/mar/12rajeev.htm), and a probe of the
        # numeric scheme for 1998 returned one URL
        dict(years=(1996, 1997), prefix="rediff.com/news/{Y}/{M}{D}",
             shard="days", capture_filter=False,
             keep=r"/news/\d{4}/\d{4}[a-z][a-z0-9]*\.htm$"),
        dict(years=(1997, 2009), prefix="rediff.com/news/{Y}/{mon}/{D}",
             shard="days", capture_filter=False,
             keep=r"/news/\d{4}/[a-z]{3}/\d{2}[a-z][a-z0-9]*\.htm$"),
    ],
    "Times of India": [
        # sequential article ids, so shard on the leading digit and let the
        # capture year select the era
        dict(years=(2001, 2012), prefix="timesofindia.indiatimes.com/articleshow/{d}",
             shard="digits", capture_filter=True,
             keep=r"/articleshow/\d{5,}\.cms$"),
        dict(years=(2008, 2026), prefix="timesofindia.indiatimes.com/india/{L}",
             shard="letters", capture_filter=True,
             keep=r"/india/[^/]+/articleshow/\d{5,}\.cms$"),
    ],
    "Indian Express": [
        dict(years=(2008, 2013), prefix="indianexpress.com/news/{L}",
             shard="letters", capture_filter=True,
             keep=r"/news/[^/]+/\d{5,}/?\d*$"),
        dict(years=(2014, 2026), prefix="indianexpress.com/article/india/{L}",
             shard="letters", capture_filter=True,
             keep=r"/article/india/(?:[a-z-]+/)?[^/]+-\d{5,}/?$"),
        dict(years=(2014, 2026), prefix="indianexpress.com/article/opinion/{L}",
             shard="letters", capture_filter=True,
             keep=r"/article/opinion/[a-z-]+/[^/]+-\d{5,}/?$"),
    ],
    "Hindustan Times": [
        # /news/<section>_<id>,<n>.htm; an id of 0 is a section front
        # <title> on these pages is the section ("Project Kashmir"), so the
        # page heading is read first; Hindustan Dainik's Hindi pages share the
        # path (sections 2031 and 2037) and are skipped at discovery
        # 2000 is left out: three runs found no capture of the scheme that year,
        # and as the thinnest cell it took a slot in every cycle
        dict(years=(2001, 2008), prefix="hindustantimes.com/news/{d}",
             shard="digits", capture_filter=True, title="heading",
             keep=r"/news/(?!2031_|2037_)\d+_[1-9]\d{3,}(?:,|%2c)\d+\.htm$"),
        # three schemes under one desk: /<slug>/article1-1289426.aspx (to about
        # 2015), /<slug>/story-<id>.html (about 2016-2019), /<slug>-<id>.html after;
        # a 2018 probe matched none of 30,824 URLs with the last pattern alone
        dict(years=(2009, 2026), prefix="hindustantimes.com/india-news/{L}",
             shard="letters", capture_filter=True,
             keep=r"/india-news/(?:[^/]+/article1-\d+\.aspx|[^/]+/story-[A-Za-z0-9]+\.html|[^/]+-\d{6,}\.html)$"),
    ],
}


def years_covered(outlet):
    lo = min(s["years"][0] for s in SOURCES[outlet])
    hi = max(s["years"][1] for s in SOURCES[outlet])
    return lo, hi


# Outlet-years that collect_live.py fills from the publishers' own date
# sitemaps, about ten times faster than the archive allows and without spending
# its budget. collect_era.py --skip-live leaves these to it.
LIVE_COVERED = {
    "Times of India": (2001, 2026),
    "Hindustan Times": (2002, 2026),
    # the publisher's daily sitemaps begin in 2009, so 2008 stays with the archive
    "Indian Express": (2009, 2026),
}
