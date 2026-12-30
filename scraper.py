#!/usr/bin/env python3
"""Construit feed.json (Hexagone, ARES, KSW, actus en francais) pour le widget Calendrier MMA."""
import os
import datetime, email.utils, html, json, pathlib, re, time, unicodedata, urllib.parse, urllib.robotparser
import xml.etree.ElementTree as ET
import requests
from bs4 import BeautifulSoup

ROOT = pathlib.Path(__file__).parent
UA = "CalendrierMMA-perso/1.0"
HEX_LIST = "https://hexagonemma.fr/en/events/"
ARES_HOME = "https://www.aresfighting.com/"
KSW_LIST = "https://www.kswmma.com/events"
KSW_WIKI = "https://en.wikipedia.org/wiki/{}_in_Konfrontacja_Sztuk_Walki"
NEWS_SITES = {"La Sueur": "https://lasueur.com/", "Combats MMA": "https://combatsmma.fr/",
              "Boxemag": "https://boxemag.ouest-france.fr/mma/", "MMA Official": "https://mma-official.com/"}
LOGO_SITES = {"rmc": "https://www.rmcsport.tv/", "canal": "https://www.canalplus.com/"}

# ARES n'affiche pas les dates sur sa page d'accueil : ajoute ici chaque nouveau gala.
ARES = {
    "47": ("2027-01-16", "19:30", "ARES 47 : Masmoudi vs Oudelha", "Palais des Sports, Marseille"),
    "48": ("2027-02-05", "19:30", "ARES 48 : O'Connor vs Diakite", "Adidas Arena, Paris"),
}

RECORD = re.compile(r"^((up|down) to\s*)?(\d+-\d+(-\d+)?)?$", re.I)
WEIGHT = re.compile(r"(title\s+)?(women'?s\s+)?(super\s+|light\s+)?(straw|fly|bantam|feather|light|welter|middle|heavy|catch)\s?weight(\s+title)?", re.I)
METHOD = re.compile(r"(unanimous decision|split decision|majority decision|decision|submission|ko/tko|tko|ko)\b(.*)$", re.I)
FR = {"unanimous decision": "Décision unanime", "split decision": "Décision partagée",
      "majority decision": "Décision majoritaire", "decision": "Décision", "submission": "Soumission"}

robots = {}
fighter_links = []  # fiches combattants reperees sur les pages des galas

def get(url):
    host = "{0.scheme}://{0.netloc}".format(urllib.parse.urlparse(url))
    if host not in robots:
        r = requests.get(host + "/robots.txt", headers={"User-Agent": UA}, timeout=20)
        rp = urllib.robotparser.RobotFileParser()
        rp.parse(r.text.splitlines() if r.ok else [])
        robots[host] = rp
    if not robots[host].can_fetch(UA, url):
        raise RuntimeError("interdit par robots.txt : " + url)
    time.sleep(2)  # on menage les sites
    r = requests.get(url, headers={"User-Agent": UA}, timeout=30)
    r.raise_for_status()
    if "charset" not in r.headers.get("content-type", "").lower():
        r.encoding = "utf-8"  # sinon les accents sont abimes
    return r.text

def lines_of(html):
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    return [l.strip() for l in soup.get_text("\n").split("\n") if l.strip()]

def fight(a, b, cat="", w="", m=""):
    return {"a": a, "b": b, "cat": cat, "w": w, "m": m, "ha": {}, "hb": {},
            "rounds": 5 if "titre" in cat.lower() else 3}

def neighbour(lines, i, step):
    """Premiere ligne avant/apres i qui n'est pas un palmares."""
    j = i + step
    while 0 <= j < len(lines):
        if not RECORD.match(lines[j]):
            return j
        j += step
    return None

def category(text):
    m = WEIGHT.search(text)
    if not m:
        return ""
    words = m.group(0)
    return ("Titre " if "title" in words.lower() else "") + re.sub(r"(?i)\s*title\s*", "", words).strip().capitalize()

def parse_hexagone(lines):
    fights, seen, last = [], set(), 0
    for i, line in enumerate(lines):
        word = line.lower()
        if word not in ("vs", "vs.", "def."):
            continue
        ia, ib = neighbour(lines, i, -1), neighbour(lines, i, 1)
        if ia is None or ib is None:
            continue
        a, b = lines[ia], lines[ib]
        if len(a) > 45 or len(b) > 45 or (a.lower(), b.lower()) in seen:
            continue
        before = " ".join(lines[max(last, ia - 4):ia])
        cat, w, m = category(before), "", ""
        if word == "def.":
            w = "a"
            found = METHOD.search(before)
            if found:
                key = found.group(1).lower()
                m = FR.get(key, key.upper())
                extra = re.findall(r"R\d|\d{1,2}:\d\d", found.group(2))
                if extra and "Décision" not in m:
                    m += " " + " ".join(extra)
        if word != "def." and any(l.lower() == "winner" for l in lines[max(last, ia - 3):ia]):
            w = "a"  # combat principal : le vainqueur est place a gauche
            after = next((METHOD.search(l) for l in lines[ib + 1:ib + 12] if METHOD.search(l)), None)
            if after:
                key = after.group(1).lower()
                m = FR.get(key, key.upper())
                extra = re.findall(r"R\d|\d{1,2}:\d\d", after.group(2))
                if extra and "Décision" not in m:
                    m += " " + " ".join(extra)
        seen.add((a.lower(), b.lower()))
        fights.append(fight(a, b, cat, w, m))
        last = ib + 1
    return fights

WHEN = re.compile(r"(\d{2})\.(\d{2})\.(\d{4})\W*(\d{1,2}:\d{2}\s*[AP]M)")

def event_start(lines):
    """La vraie date du gala est la seule suivie d'une heure ; le bandeau n'en a pas."""
    for i in range(len(lines)):
        found = WHEN.search(" ".join(lines[i:i + 3]))
        if found and re.match(r".{0,8}?\d{2}\.\d{2}\.\d{4}", lines[i]):
            return i, found
    return 0, None

def hexagone():
    html = get(HEX_LIST)
    links = []
    for tag in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        url = urllib.parse.urljoin(HEX_LIST, tag["href"]).split("#")[0]
        if "/en/event/" in url and url not in links:
            links.append(url)
    events = []
    for url in links[:30]:
        try:
            page = get(url)
            for tag in BeautifulSoup(page, "html.parser").find_all("a", href=True):
                link = urllib.parse.urljoin(url, tag["href"]).split("#")[0]
                if "/combattant/" in link and link not in fighter_links:
                    fighter_links.append(link)
            lines = lines_of(page)
            start, d = event_start(lines)
            if not d:
                print("sans date :", url)
                continue
            lines = lines[start:]  # ignore le bandeau "Next event" place en haut de chaque page
            date = f"{d[3]}-{d[2]}-{d[1]}"
            title = BeautifulSoup(page, "html.parser").title
            name = re.split(r"\s+[-–|]\s+", title.get_text().strip())[0] if title else "Hexagone MMA"
            ev = {"promo": "hexagone", "date": date, "name": name, "fights": parse_hexagone(lines)}
            if d[4]:
                t = time.strptime(d[4].replace(" ", ""), "%I:%M%p")
                summer = "03-28" <= date[5:] < "10-31"  # heure d'ete (approximation 2027)
                ev["time"] = f"{date}T{t.tm_hour:02d}:{t.tm_min:02d}:00{'+02:00' if summer else '+01:00'}"
            events.append(ev)
            debug("hexagone-" + date, lines)
        except Exception as err:
            print("erreur", url, err)
    return events

def parse_ares(lines):
    cards, current = {}, None
    for i, line in enumerate(lines):
        title = re.match(r"^ARES\s+(\d+)\b", line, re.I)
        if title:
            current = title[1]
            cards.setdefault(current, [])
            continue
        if re.match(r"(?i)^(buy|acheter|billet)", line):
            current = None
        if not current:
            continue
        pair = re.match(r"^(.{3,40}?)\s+vs\.?\s+(.{3,40})$", line, re.I)
        if pair:
            a, b = pair[1], pair[2]
        elif line.lower() in ("vs", "vs.") and 0 < i < len(lines) - 1:
            a, b = lines[i - 1], lines[i + 1]
        else:
            continue
        if all(f["a"].lower() != a.lower() for f in cards[current]):
            cards[current].append(fight(a, b))
    return cards

def ares():
    lines = lines_of(get(ARES_HOME))
    debug("ares-accueil", lines)
    events = []
    for num, fights in parse_ares(lines).items():
        if num in ARES and fights:
            date, hour, name, venue = ARES[num]
            events.append({"promo": "ares", "date": date, "time": f"{date}T{hour}:00+01:00",
                           "name": name, "lieu": venue, "fights": fights})
        elif fights:
            print(f"ARES {num} trouve mais sans date : ajoute-le dans ARES en haut de scraper.py")
    return events

def local_time(date, hour):
    summer = "03-28" <= date[5:] < "10-31"  # heure d'ete (approximation 2027)
    return f"{date}T{hour}:00{'+02:00' if summer else '+01:00'}"

def parse_ksw(lines, url):
    """Page d'un gala sur kswmma.com : date, salle et combat principal."""
    when = at = None
    for i in range(len(lines)):
        when = re.search(r"(\d{4}-\d\d-\d\d)\s*\|\s*(\d\d:\d\d)", " ".join(lines[i:i + 3]))
        if when and re.match(r"\d{4}-\d\d-\d\d", lines[i]):
            at = i
            break
    num = re.search(r"ksw-(\d+)", url)
    if not when or not num:
        return None
    venue = next((l for l in lines[at:at + 5] if "," in l and not re.search(r"\d{4}|\|", l)), "")
    card = []
    for i in range(1, at):
        if lines[i].lower() in ("vs", "vs."):
            title = next((l for l in reversed(lines[max(0, i - 4):i - 1]) if "TITLE" in l.upper()), "")
            card.append(fight(lines[i - 1].title(), lines[i + 1].title(),
                              category(title.upper().replace("KSW", "").lower()) if title else ""))
            break
    return {"promo": "ksw", "date": when[1], "time": local_time(when[1], when[2]), "name": "KSW " + num[1],
            "lieu": venue.title(), "fights": card}

def parse_wiki(page):
    """Tableaux de resultats de Wikipedia : {numero du gala: [combats]}."""
    cards, num = {}, None
    for tag in BeautifulSoup(page, "html.parser").find_all(["h2", "h3", "tr"]):
        if tag.name != "tr":
            found = re.search(r"KSW\s+(\d+)", tag.get_text())
            if found:
                num = found[1]
            elif tag.name == "h2":
                num = None
            continue
        cells = [re.sub(r"\[[^\]]*\]|\((c|ic)\)", "", c.get_text(" ")).strip() for c in tag.find_all(["td", "th"])]
        sep = next((i for i, c in enumerate(cells) if c.lower() in ("def.", "vs.")), None)
        if num is None or sep is None or sep < 1 or sep + 1 >= len(cells):
            continue
        a, b = cells[sep - 1], cells[sep + 1]
        cat = category(cells[sep - 2]) if sep >= 2 else ""
        w = m = ""
        if cells[sep].lower() == "def.":
            w = "a"
            raw = cells[sep + 2] if sep + 2 < len(cells) else ""
            found = re.match(r"(?i)(TKO|KO|submission|decision)\s*(\((.*?)\))?", raw)
            if found:
                kind = found[1].lower()
                m = {"tko": "KO/TKO", "ko": "KO/TKO", "submission": "Soumission", "decision": "Décision"}[kind]
                if kind == "decision" and found[3]:
                    m = FR.get(found[3].strip().lower() + " decision", m)
                rest = cells[sep + 3:sep + 5]
                if kind != "decision" and len(rest) == 2 and rest[0].isdigit():
                    m += f" R{rest[0]} {rest[1]}"
            if re.search(r"(?i)no contest|draw", raw):
                w, m = "nc", raw
        cards.setdefault(num, []).append(fight(a, b, cat, w, m))
    return cards

def ksw():
    page = get(KSW_LIST)
    links = []
    for tag in BeautifulSoup(page, "html.parser").find_all("a", href=True):
        url = urllib.parse.urljoin(KSW_LIST, tag["href"]).split("#")[0]
        if "/gala/" in url and url not in links:
            links.append(url)
    events = []
    for url in links[:10]:
        try:
            lines = lines_of(get(url))
            ev = parse_ksw(lines, url)
            if ev:
                events.append(ev)
                debug("ksw-" + ev["date"], lines)
        except Exception as err:
            print("erreur", url, err)
    year = datetime.date.today().year
    full = {}
    for y in (year - 1, year, year + 1):
        try:
            full.update(parse_wiki(get(KSW_WIKI.format(y))))
        except Exception as err:
            print("wikipedia", y, err)
    for ev in events:
        card = full.get(ev["name"].split()[-1], [])
        if len(card) > len(ev["fights"]) or any(f["w"] for f in card):
            ev["fights"] = card
    return events

def rss_image(it, body):
    for el in it:
        if el.tag.endswith(("enclosure", "content", "thumbnail")) and el.get("url", "").startswith("https://") \
                and re.search(r"(?i)\.(jpe?g|png|webp)", el.get("url")):
            return el.get("url")
    m = re.search(r'<img[^>]+src="(https://[^"]+)"', body)
    return m.group(1) if m else ""

def frame_ok(url):
    """Le site accepte-t-il que sa page soit affichee dans le widget ?"""
    try:
        with requests.get(url, headers={"User-Agent": UA}, timeout=20, stream=True) as r:
            policy = r.headers.get("content-security-policy", "").lower()
            return r.ok and not r.headers.get("x-frame-options") and "frame-ancestors" not in policy
    except requests.RequestException:
        return False

def parse_rss(xml, source):
    items = []
    for it in ET.fromstring(xml.strip()).iter("item"):
        text = lambda tag: (it.findtext(tag) or "").strip()
        title, link = html.unescape(text("title")), text("link")
        summary = " ".join(BeautifulSoup(text("description"), "html.parser").get_text(" ").split())
        if not title or not link.startswith("http"):
            continue
        if not re.search(r"(?i)\b(mma|ufc|ksw|ares|hexagone|pfl|mvp|octogone)\b", title + " " + summary):
            continue
        try:
            date = email.utils.parsedate_to_datetime(text("pubDate")).isoformat()
        except (TypeError, ValueError):
            continue
        body = "".join(el.text or "" for el in it if el.tag.endswith("encoded")) + text("description")
        items.append({"title": title, "link": link, "source": source, "date": date, "img": rss_image(it, body),
                      "summary": summary[:600] + ("…" if len(summary) > 600 else "")})
    return items[:8]

def news():
    items = []
    for name, site in NEWS_SITES.items():
        try:
            link = BeautifulSoup(get(site), "html.parser").find("link", type="application/rss+xml")
            feed = urllib.parse.urljoin(site, link["href"] if link else "feed/")
            found = parse_rss(get(feed), name)
            if found:
                allowed = frame_ok(found[0]["link"])
                for item in found:
                    item["frame"] = allowed
            print("actus", name, len(found))
            items += found
        except Exception as err:
            print("actus en echec :", name, err)
    stamp = lambda n: datetime.datetime.fromisoformat(n["date"]).timestamp()
    return sorted(items, key=stamp, reverse=True)[:25]

def logos(known):
    """Adresse de l'icone officielle de chaque diffuseur (l'image reste sur leur site)."""
    for key, site in LOGO_SITES.items():
        try:
            soup = BeautifulSoup(get(site), "html.parser")
            icon = soup.find("link", rel="apple-touch-icon") or soup.find("link", rel="icon")
            known[key] = urllib.parse.urljoin(site, icon["href"] if icon else "/favicon.ico")
        except Exception as err:
            known.setdefault(key, urllib.parse.urljoin(site, "/favicon.ico"))
            print("logo introuvable", key, err)
    return known

# ---------- videos (API officielle YouTube, cle gratuite dans le secret YT_API_KEY) ----------
YT_API = "https://www.googleapis.com/youtube/v3/"
YT_CHANNELS = {  # identifiant ou @nom de chaine -> nombre de pages de 50 videos a lire
    "UCDqrC9HH1w7hyZCspmukU6A": 6,  # RMC Sport Combat (resumes en francais)
    "@ufc": 6, "@PFLMMA": 2, "@HEXAGONEMMA": 4,
    "UCKvc7DzyLhhECmqqN81YYhA": 3,  # ARES
    "UCv_fwQqff6zEFDxfJh_03fg": 3,  # KSW
}
KEEP = r"(?i)r[ée]sum[ée]|highlight|recap|\bko\b|knockout|submission|soumission|finish|full fight|combat complet|\bvs?\b"
DROP = r"(?i)weigh|pes[ée]e|conf[ée]rence|countdown|embedded|preview|face.?off|workout|\blive\b|trailer|bande.annonce|pronostic"

def yt(path, key, **params):
    r = requests.get(YT_API + path, params={**params, "key": key}, timeout=30)
    if not r.ok:  # ne jamais afficher l'adresse : elle contient la cle
        raise RuntimeError(f"YouTube a repondu {r.status_code} sur {path}")
    return r.json()

def videos(known):
    key = os.environ.get("YT_API_KEY", "").strip()
    if not key:
        print("videos : pas de cle YT_API_KEY, etape ignoree")
        return known
    seen = {v["id"]: v for v in known}
    new = {}
    for channel, pages in YT_CHANNELS.items():
        try:
            if channel.startswith("@"):
                info = yt("channels", key, part="contentDetails", forHandle=channel)
                uploads = info["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
            else:
                uploads = "UU" + channel[2:]
            token, count = "", 0
            for _ in range(pages):
                page = yt("playlistItems", key, part="snippet,contentDetails", playlistId=uploads,
                          maxResults=50, **({"pageToken": token} if token else {}))
                for it in page.get("items", []):
                    vid, title = it["contentDetails"].get("videoId"), html.unescape(it["snippet"]["title"])
                    date = it["contentDetails"].get("videoPublishedAt")
                    if vid and date and vid not in seen and re.search(KEEP, title) and not re.search(DROP, title):
                        new[vid] = {"id": vid, "title": title, "date": date}
                        count += 1
                token = page.get("nextPageToken", "")
                if not token:
                    break
            print("videos", channel, count, "nouvelles")
        except Exception as err:
            print("videos en echec :", channel, err)
    ids = list(new)
    for n in range(0, len(ids), 50):  # retirer celles dont la lecture hors YouTube est interdite
        try:
            for it in yt("videos", key, part="status", id=",".join(ids[n:n + 50])).get("items", []):
                if it["status"].get("embeddable"):
                    seen[it["id"]] = new[it["id"]]
        except Exception as err:
            print("videos : verification en echec", err)
    return sorted(seen.values(), key=lambda v: v["date"], reverse=True)[:1500]

def debug(name, lines):
    (ROOT / "debug").mkdir(exist_ok=True)
    (ROOT / "debug" / f"{name}.txt").write_text("\n".join(lines), encoding="utf-8")

# ---------- cartes completes : deuxieme source (Boxemag) ----------
BOXEMAG = "https://boxemag.ouest-france.fr"
BOXEMAG_LISTS = [BOXEMAG + "/evenement/", BOXEMAG + "/evenement/?pays=france",
                 BOXEMAG + "/organisation/hexagone-mma/"]
KILOS = {"52": "Strawweight", "57": "Flyweight", "61": "Bantamweight", "66": "Featherweight", "70": "Lightweight",
         "77": "Welterweight", "84": "Middleweight", "93": "Light heavyweight", "120": "Heavyweight"}
SOON = 80  # jours

def links_in(page, base, part):
    out = []
    for tag in BeautifulSoup(page, "html.parser").find_all("a", href=True):
        url = urllib.parse.urljoin(base, tag["href"]).split("#")[0]
        if url.startswith(BOXEMAG + part) and url != BOXEMAG + part and url not in out:
            out.append(url)
    return out

def upcoming(ev):
    days = (datetime.date.fromisoformat(ev["date"]) - datetime.date.today()).days
    return 0 <= days <= SOON

def number(ev):
    m = re.match(r"(?i)^(hexagone mma|ares|ksw)\s*(\d+)", ev["name"])
    return m[2] if m else ""

def same_fighter(a, b):
    """Meme personne ? (ordre des noms inverse, prenom compose...)"""
    ta, tb = sorted(norm(x) for x in a.split()), sorted(norm(x) for x in b.split())
    if ta == tb or norm(a) == norm(b):
        return True
    return norm(a.split()[-1]) == norm(b.split()[-1]) and (len(ta) == 1 or len(tb) == 1 or norm(a)[:1] == norm(b)[:1])

def booked(fights, a, b):
    return any(same_fighter(x, y) for f in fights for x in (f["a"], f["b"]) for y in (a, b))

def parse_bout(page, ev):
    """Page d'un combat : le titre donne les noms, le texte doit citer le bon gala."""
    soup = BeautifulSoup(page, "html.parser")
    title = soup.title.get_text().strip() if soup.title else ""
    m = re.match(r"^\s*(.{3,40}?)\s+vs\.?\s+(.{3,40}?)\s+[-–|]", title, re.I)
    text = " ".join(lines_of(page))
    promo = {"hexagone": r"hexagone(\s+mma)?", "ares": r"ares(\s+fighting)?", "ksw": "ksw"}[ev["promo"]]
    if not m or not re.search(r"(?i)\b%s\s*%s\b" % (promo, number(ev)), text):
        return None
    kg = re.search(r"-\s?(\d{2,3})\s?kg", text)
    return [m[1].strip(), m[2].strip(), KILOS.get(kg[1], "") if kg else ""]

def complete_cards(events, cache):
    """Ajoute aux cartes officielles les combats que la deuxieme source connait en plus."""
    wanted = [e for e in events if e["promo"] in ("hexagone", "ares", "ksw") and upcoming(e) and number(e)]
    pages = []
    for url in BOXEMAG_LISTS:
        try:
            pages += [u for u in links_in(get(url), url, "/evenement/") if "?" not in u and u not in pages]
        except Exception as err:
            print("boxemag liste", url, err)
    for ev in wanted:
        slug = {"hexagone": "hexagone(-mma)?", "ares": "ares(-fighting)?(-championship)?", "ksw": "ksw"}[ev["promo"]]
        found = [u for u in pages if re.search(r"/evenement/%s-%s(\D|$)" % (slug, number(ev)), u)]
        if not found:
            print("boxemag : pas de page pour", ev["name"])
            continue
        try:
            added, place = 0, -1  # place = position du combat precedent sur la carte
            for url in links_in(get(found[0]), found[0], "/combat/")[:20]:
                if url not in cache:
                    bout = parse_bout(get(url), ev)
                    if not bout:
                        continue
                    cache[url] = bout
                a, b, cat = cache[url]
                at = next((i for i, f in enumerate(ev["fights"]) if booked([f], a, b)), None)
                if at is None:
                    place += 1  # meme ordre que la deuxieme source, pas en fin de soiree
                    ev["fights"].insert(place, dict(fight(a, b, cat), src="boxemag"))
                    added += 1
                else:
                    place = at
            print("boxemag", ev["name"], "+", added, "combats")
        except Exception as err:
            print("boxemag", ev["name"], err)

def pair(f):
    return tuple(sorted((norm(f["a"]), norm(f["b"]))))

def track_changes(events, before):
    """Note ce qui a change sur les cartes a venir (garde 14 jours)."""
    now = datetime.datetime.now(datetime.timezone.utc)
    for ev in events:
        old = before.get((ev["promo"], ev["date"]))
        log = [c for c in (old or {}).get("changes", []) if (now - datetime.datetime.fromisoformat(c["t"])).days < 14]
        if old and old["fights"] and upcoming(ev):
            was, is_ = {pair(f): f for f in old["fights"]}, {pair(f): f for f in ev["fights"]}
            gone = [f for k, f in was.items() if k not in is_]
            new = [f for k, f in is_.items() if k not in was]
            if len(gone) <= max(2, len(was) // 2):  # au-dela, c'est plutot une page mal lue
                for f in list(new):
                    for g in list(gone):
                        stays = [x for x in (f["a"], f["b"]) if norm(x) in pair(g)]
                        if stays and g in gone and f in new:
                            foe = f["b"] if stays[0] == f["a"] else f["a"]
                            log.append({"t": now.isoformat(timespec="seconds"), "txt": f"Nouvel adversaire pour {stays[0]} : {foe}"})
                            new.remove(f)
                            gone.remove(g)
                log += [{"t": now.isoformat(timespec="seconds"), "txt": f"Ajouté : {f['a']} vs {f['b']}"} for f in new]
                log += [{"t": now.isoformat(timespec="seconds"), "txt": f"Retiré : {f['a']} vs {f['b']}"} for f in gone]
        if log:
            ev["changes"] = log[-12:]
        else:
            ev.pop("changes", None)

def norm(name):
    plain = unicodedata.normalize("NFD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "", plain.lower())

def parse_fighter(html, url):
    soup = BeautifulSoup(html, "html.parser")
    head = soup.find("h1")
    name = " ".join(head.get_text(" ").split()) if head else ""
    if not norm(name):
        return None
    info = {"name": name, "url": url}
    images = [(urllib.parse.urljoin(url, i.get("data-src") or i.get("src") or ""), (i.get("alt") or "").strip())
              for i in soup.find_all("img")]
    # photo : l'image dont le texte alternatif est le nom du combattant ; drapeau : l'image suivante
    for n, (src, alt) in enumerate(images):
        if norm(alt) == norm(name) and "/uploads/" in src:
            info["photo"] = src
            if n + 1 < len(images):
                flag, country = images[n + 1]
                if "/uploads/" in flag and country and not re.search(r"(?i)hexagone|logo", country):
                    info["flag"], info["country"] = flag, country
            break
    text = " ".join(lines_of(html))
    size = re.search(r"\b(1[4-9]\d|2[01]\d)\s*cm\b", text)
    age = re.search(r"\b(\d{2})\s*y/o", text)
    record = [re.search(r"\b(\d+)\s+%s\b" % w, text, re.I) for w in ("Wins?", "Loss(?:es)?", "Draws?")]
    if size:
        info["heightCm"] = int(size[1])
    if age:
        info["age"] = int(age[1])
    if record[0] and record[1]:
        info["record"] = "-".join(r[1] if r else "0" for r in record)
    return info

def fighters(known):
    today = datetime.date.today()
    seen = {f.get("url"): f for f in known.values()}
    done = 0
    for url in fighter_links:
        old = seen.get(url)
        if old and (today - datetime.date.fromisoformat(old["checked"])).days < 7:
            continue  # deja lu cette semaine
        if done >= 120:
            break  # le reste au prochain passage
        done += 1
        try:
            info = parse_fighter(get(url), url)
            if info:
                key = norm(info["name"])
                known[key] = {**known.get(key, {}), **info, "checked": today.isoformat()}
        except Exception as err:
            print("fiche illisible", url, err)
    print("fiches lues :", done, "| combattants :", len(known),
          "| avec photo :", sum(1 for f in known.values() if f.get("photo")))
    return known

def main():
    path = ROOT / "feed.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    old = data.get("events", []) if data.get("v") == 2 else []  # repart de zero : l'ancien flux avait des dates fausses
    read = data.get("sources", {})  # date de la derniere lecture reussie par source
    merged = {(e["promo"], e["date"]): e for e in old}
    before = json.loads(json.dumps(old))  # copie pour reperer les changements
    before = {(e["promo"], e["date"]): e for e in before}
    for source in (hexagone, ares, ksw):
        try:
            found = source()
            if any(ev["fights"] for ev in found):
                read[source.__name__] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
            for ev in found:
                previous = merged.get((ev["promo"], ev["date"]))
                # ne jamais remplacer une carte remplie par une page vide ou illisible
                if previous and previous["fights"] and (not ev["fights"] or
                        ev["promo"] == "ksw" and len(previous["fights"]) > len(ev["fights"])):
                    ev["fights"] = previous["fights"]
                if re.search(r"\d", ev["name"]):  # gala numerote reporte : on oublie l'ancienne date
                    for k in [k for k, e in merged.items()
                              if e["promo"] == ev["promo"] and e["name"] == ev["name"] and k[1] != ev["date"]]:
                        del merged[k]
                merged[(ev["promo"], ev["date"])] = ev
                print(ev["promo"], ev["date"], ev["name"], len(ev["fights"]), "combats,",
                      sum(1 for f in ev["fights"] if f["w"]), "resultats")
        except Exception as err:
            print("source en echec :", source.__name__, err)
    events = sorted(merged.values(), key=lambda e: e["date"])
    if not events:
        raise SystemExit("Aucun gala lu : feed.json non modifie")
    cache = data.get("bouts", {})
    try:
        complete_cards(events, cache)
        # Boxemag injoignable ? on garde les combats ajoutes la fois precedente
        for ev in events:
            prev = before.get((ev["promo"], ev["date"]))
            if prev:  # reste vrai apres le gala, pour ne pas perdre les pronos
                ev["fights"] += [f for f in prev["fights"] if f.get("src") and not booked(ev["fights"], f["a"], f["b"])]
        track_changes(events, before)
    except Exception as err:
        print("cartes completes en echec :", err)
    headlines = news()
    if headlines:
        read["news"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    out = {"v": 2, "sources": read, "events": events, "fighters": fighters(data.get("fighters", {})),
           "videos": videos(data.get("videos", [])), "news": headlines or data.get("news", []), "logos": logos(data.get("logos", {})), "bouts": cache}
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

if __name__ == "__main__":
    main()
