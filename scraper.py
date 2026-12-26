#!/usr/bin/env python3
"""Construit feed.json (cartes et resultats Hexagone, cartes ARES) pour le widget Calendrier MMA."""
import datetime, json, pathlib, re, time, unicodedata, urllib.parse, urllib.robotparser
import requests
from bs4 import BeautifulSoup

ROOT = pathlib.Path(__file__).parent
UA = "CalendrierMMA-perso/1.0"
HEX_LIST = "https://hexagonemma.fr/en/events/"
ARES_HOME = "https://www.aresfighting.com/"

# ARES n'affiche pas les dates sur sa page d'accueil : ajoute ici chaque nouveau gala.
ARES = {
    "47": ("2027-01-16", "19:00", "ARES 47 : Masmoudi vs Oudelha", "Palais des Sports, Marseille"),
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
                extra = re.findall(r"R\d|\d:\d\d", found.group(2))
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

def debug(name, lines):
    (ROOT / "debug").mkdir(exist_ok=True)
    (ROOT / "debug" / f"{name}.txt").write_text("\n".join(lines), encoding="utf-8")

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
    for source in (hexagone, ares):
        try:
            found = source()
            if any(ev["fights"] for ev in found):
                read[source.__name__] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
            for ev in found:
                previous = merged.get((ev["promo"], ev["date"]))
                # ne jamais remplacer une carte remplie par une page vide ou illisible
                if previous and previous["fights"] and not ev["fights"]:
                    ev["fights"] = previous["fights"]
                merged[(ev["promo"], ev["date"])] = ev
                print(ev["promo"], ev["date"], ev["name"], len(ev["fights"]), "combats,",
                      sum(1 for f in ev["fights"] if f["w"]), "resultats")
        except Exception as err:
            print("source en echec :", source.__name__, err)
    events = sorted(merged.values(), key=lambda e: e["date"])
    if not events:
        raise SystemExit("Aucun gala lu : feed.json non modifie")
    path.write_text(json.dumps({"v": 2, "sources": read, "events": events, "fighters": fighters(data.get("fighters", {}))}, ensure_ascii=False, indent=1), encoding="utf-8")

if __name__ == "__main__":
    main()
