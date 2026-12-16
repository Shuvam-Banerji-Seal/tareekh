"""Paced HTTP for every pass that reads the Wayback Machine or a publisher.

On 2 October 2026 the archive's playback refused this host outright after
validation ran at about three requests a second: 9 of 10 connections were
refused even at one per three seconds, and the block took over an hour to
lift. The collector was paced after that, but the date and author recovery
passes were not, and the ECIR loop runs all of them. Pacing therefore lives
here, so that every pass shares one set of rules:

  * a minimum interval between requests to a host, shared by all threads, with
    a penalty that grows on 429/5xx and decays on success (Pacer);
  * a circuit breaker that pauses every thread when most recent archive
    requests were refused, instead of retrying into a block (Breaker);
  * charset handling that follows browsers (decode);
  * a same-page check on redirects. An old article URL on a publisher's live
    site often redirects to the homepage or a section front, whose metadata
    then gives today's date, a stranger's byline or the site's name as the
    headline. A fetch that asks for one page and lands on another raises
    Redirected rather than returning the wrong page's text.

The interval is shared across processes as well as threads: each host's next
permitted time lives in data/ecir/.pace/<host>, read and advanced under an
exclusive flock. A manual validation run, a second collector and the loop
therefore queue behind one another instead of each spending the full budget.
"""

import collections
import fcntl
import gzip
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

logger = logging.getLogger("pacing")

# The crawler names itself and how to reach its authors, and robots.txt is read
# for that name (robots_allows). Until 30 October 2026 it sent a desktop
# browser's string; the paper discloses this.
UA_TOKEN = "INDB-research"
UA = f"{UA_TOKEN}/1.0 (academic news archive; mailto:sbs22ms076@iiserkol.ac.in)"
CDX_INTERVAL = 2.5        # the CDX server throttles hard; one query every 2.5 s
WAYBACK_INTERVAL = 1.5    # playback; shared with CDX, both are web.archive.org
LIVE_INTERVAL = 1.0       # publishers' own servers get one a second
ARCHIVE_HOSTS = ("web.archive.org", "archive.org")
PACE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "ecir", ".pace")


class Pacer:
    """Minimum interval between requests to one host, shared across threads."""

    def __init__(self):
        self.lock = threading.Lock()
        self.next_ok = collections.defaultdict(float)
        self.penalty = collections.defaultdict(float)

    def _reserve(self, host, gap):
        """Claim the next slot for host across processes; returns its start time."""
        path = os.path.join(PACE_DIR, re.sub(r"[^\w.-]", "_", host))
        with open(path, "a+") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                f.seek(0)
                try:
                    shared = float(f.read().strip() or 0)
                except ValueError:
                    shared = 0.0
                start = max(time.time(), shared, self.next_ok[host])
                f.seek(0)
                f.truncate()
                f.write(f"{start + gap:.3f}")
                f.flush()
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)
        return start

    def wait(self, host, interval):
        with self.lock:
            gap = interval + self.penalty[host]
            try:
                start = self._reserve(host, gap)
            except OSError:
                # no shared state (read-only checkout): fall back to this process
                start = max(time.time(), self.next_ok[host])
            self.next_ok[host] = start + gap
        delay = start - time.time()
        if delay > 0:
            time.sleep(delay)

    # A failure slows every later request to the host, not just a retry, but
    # only by up to 8 s, and each success halves the penalty. The first version
    # capped it at 30 s and took 10% off per success; with ordinary timeouts on
    # one request in five that held the collector at one request per 30 s for
    # 52 minutes on 2 October while the archive was answering in a second.
    # Refusals are the breaker's job, not the pacer's.
    MAX_PENALTY = 8.0

    def backoff(self, host):
        with self.lock:
            self.penalty[host] = min(self.penalty[host] * 2 + 1.0, self.MAX_PENALTY)

    def relax(self, host):
        with self.lock:
            self.penalty[host] = self.penalty[host] * 0.5 if self.penalty[host] > 0.1 else 0.0


os.makedirs(PACE_DIR, exist_ok=True)
PACER = Pacer()


class Breaker:
    """Pause every thread when most recent archive requests were refused."""

    def __init__(self, window=30, threshold=0.6, pause=600):
        self.lock = threading.Lock()
        self.recent = collections.deque(maxlen=window)
        self.threshold, self.pause = threshold, pause
        self.open_until = 0.0
        self.trips = 0

    def record(self, ok):
        with self.lock:
            self.recent.append(ok)
            if (len(self.recent) == self.recent.maxlen
                    and self.recent.count(False) / len(self.recent) >= self.threshold
                    and time.time() >= self.open_until):
                self.open_until = time.time() + self.pause
                self.trips += 1
                self.recent.clear()
                logger.warning("archive refusing requests; pausing %ds (trip %d)", self.pause, self.trips)

    def wait(self):
        delay = self.open_until - time.time()
        if delay > 0:
            time.sleep(delay)


BREAKER = Breaker()


def decode(raw, declared=None):
    """Bytes to text without U+FFFD where the page was not UTF-8.

    Pre-2012 Indian pages were often Windows-1252, whose curly quotes are
    invalid UTF-8: decoded with errors="replace" they became "�lapses�".
    Try the declared charset, then UTF-8 strictly, then Windows-1252."""
    # browsers decode pages labelled ISO-8859-1 as Windows-1252 (WHATWG), and so
    # must we: Latin-1 turns its curly quotes into C1 controls ("\x91Time now\x92")
    if declared and declared.lower().replace("_", "-") in ("iso-8859-1", "latin-1", "latin1",
                                                            "us-ascii", "ascii", "iso8859-1"):
        declared = "cp1252"
    for enc in [declared, "utf-8"]:
        if not enc:
            continue
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("cp1252", "replace")


class Redirected(Exception):
    """The request was redirected to a different page."""

    def __init__(self, asked, landed):
        super().__init__(f"{asked} -> {landed}")
        self.asked, self.landed = asked, landed


WAYBACK_URL = re.compile(r"^https?://(?:web\.)?archive\.org/web/\d+[a-z_]*/(.+)$", re.I)


def original_of(url):
    """The publisher URL inside a Wayback playback URL, or the URL itself."""
    m = WAYBACK_URL.match(url)
    return m.group(1) if m else url


def _page_key(url):
    parts = urllib.parse.urlsplit(url if "://" in url else "http://" + url)
    host = parts.hostname or ""
    host = host[4:] if host.startswith("www.") else host
    return host.lower(), urllib.parse.unquote(parts.path).rstrip("/").lower()


def same_page(asked, landed):
    """Whether `landed` is the page `asked` named, after any redirects.

    True for an identical host and path (scheme, www., port, query and a
    trailing slash ignored), and for a move to a new path that keeps the
    article's own number (six or more digits), which is how The Hindu, the
    Times of India and the Hindustan Times redirected old URLs to new schemes.
    False for a move to a root, section front or unrelated page."""
    a_host, a_path = _page_key(original_of(asked))
    l_host, l_path = _page_key(original_of(landed))
    if (a_host, a_path) == (l_host, l_path):
        return True
    if l_path.count("/") < 1 or len(l_path) < 12:
        return False
    ids = re.findall(r"\d{6,}", a_path)
    return bool(ids) and max(ids, key=len) in l_path


def host_interval(url):
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return WAYBACK_INTERVAL if host.endswith(ARCHIVE_HOSTS) else LIVE_INTERVAL


def http_get(url, timeout=45, interval=None, check_redirect=False, with_status=False,
             with_landed=False):
    """GET one URL under the host's pacing; the text, or (text, status[, landed]).

    check_redirect raises Redirected when the response is a different page from
    the one asked for. Archive requests also feed and obey the breaker. A
    redirect that urllib followed was a second request, so it is charged to the
    host's budget afterwards."""
    parts = urllib.parse.urlsplit(url)
    host = parts.netloc.lower()
    archive = (parts.hostname or "").lower().endswith(ARCHIVE_HOSTS)
    if archive:
        BREAKER.wait()
    PACER.wait(host, host_interval(url) if interval is None else interval)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read(5_000_000)
            declared = r.headers.get_content_charset()
            landed, status = r.geturl(), r.status
            if r.headers.get("Content-Encoding") == "gzip":
                try:
                    raw = gzip.decompress(raw)
                except OSError:
                    pass
    except urllib.error.HTTPError as e:
        if e.code == 429 or e.code >= 500:
            PACER.backoff(host)
        if archive:
            BREAKER.record(e.code not in (429, 503))
        raise
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
        PACER.backoff(host)
        if archive:
            BREAKER.record(False)
        raise
    PACER.relax(host)
    if archive:
        BREAKER.record(True)
    if landed != url:
        PACER.wait(host, host_interval(url) if interval is None else interval)
    if check_redirect and landed != url and not same_page(url, landed):
        raise Redirected(url, landed)
    text = decode(raw, declared)
    if with_landed:
        return text, status, landed
    return (text, status) if with_status else text


_ROBOTS, _ROBOTS_LOCK = {}, threading.Lock()


def robots_for(host, scheme="https"):
    """The host's robots.txt, parsed, read once per process. Following RFC 9309,
    a robots.txt that is missing (4xx) allows everything, and one that cannot be
    read (5xx, network failure) disallows everything. Returns (parser, status)."""
    import urllib.robotparser
    with _ROBOTS_LOCK:
        if host in _ROBOTS:
            return _ROBOTS[host]
    rp = urllib.robotparser.RobotFileParser()
    try:
        rp.parse(http_get(f"{scheme}://{host}/robots.txt", timeout=30).splitlines())
        status = "read"
    except urllib.error.HTTPError as e:
        if 400 <= e.code < 500:
            rp.allow_all, status = True, f"missing ({e.code})"
        else:
            rp.disallow_all, status = True, f"unreadable ({e.code})"
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError, Redirected) as e:
        rp.disallow_all, status = True, f"unreadable ({type(e).__name__})"
    with _ROBOTS_LOCK:
        _ROBOTS[host] = (rp, status)
    return rp, status


def robots_allows(url, agent=UA_TOKEN):
    """Whether the URL's host's robots.txt allows this crawler to fetch it."""
    parts = urllib.parse.urlsplit(url)
    rp, _ = robots_for(parts.netloc.lower(), parts.scheme or "https")
    return rp.can_fetch(agent, url)


CAPTURE_TS = re.compile(r"/web/(\d{14})")


def fetch_capture(url, when="1996", timeout=60):
    """(text, status, capture_timestamp) for the archived capture of `url`
    nearest `when` (YYYY or longer; "1996" means the earliest).

    Playback redirects to the nearest capture itself, so this needs no call to
    the availability API (archive.org/wayback/available), which throttles far
    harder than playback: it answered 429 after a few dozen lookups on
    2 October 2026 while playback was serving normally. Raises Redirected if
    the nearest capture is of a different page (a captured redirect)."""
    text, status, landed = http_get(f"https://web.archive.org/web/{when}id_/{url}", timeout=timeout,
                                    check_redirect=True, with_landed=True)
    m = CAPTURE_TS.search(landed)
    return text, status, (m.group(1) if m else None)
