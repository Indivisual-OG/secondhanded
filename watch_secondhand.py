#!/usr/bin/env python3
"""
watch_secondhand.py – watch the 40C3 pretix ticket marketplace for new listings
and notify you immediately.

Stdlib only (Python 3.8+). No pip installs needed.

Usage examples
--------------
  # push notification to your phone via ntfy.sh (easiest):
  ./watch_secondhand.py --ntfy my-secret-topic-name

  # Telegram bot:
  ./watch_secondhand.py --telegram-token 123:ABC --telegram-chat 987654

  # desktop popup + terminal bell only:
  ./watch_secondhand.py --desktop --bell

  # verify your notification setup first:
  ./watch_secondhand.py --ntfy my-topic --test-notify

  # run a single check (for cron) instead of looping:
  ./watch_secondhand.py --ntfy my-topic --once

All options can also be given as environment variables (see --help).

Please be gentle with the site: the marketplace page explicitly says it will be
shut down if they see irresponsible scraping. The default interval (60 s) is
plenty — don't crank it down to a few seconds.
"""

import argparse
import html
import http.cookiejar
import json
import os
import random
import re
import smtplib
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from email.message import EmailMessage

DEFAULT_URL = "https://tickets.events.ccc.de/40c3/secondhand/"
DEFAULT_INTERVAL = 60  # seconds
MIN_INTERVAL = 20      # hard floor, to keep us polite
USER_AGENT = "Mozilla/5.0 (compatible; secondhand-watcher/1.0; personal, low-frequency)"

# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #

NO_TICKETS_RE = re.compile(r"No tickets available at the moment", re.I)
INACTIVE_RE = re.compile(r"marketplace is not currently active", re.I)
PANEL_RE = re.compile(r'<div class="panel panel-default">(.*?)</div>\s*</div>\s*</div>', re.S)
TITLE_RE = re.compile(r'<h3 class="panel-title">(.*?)</h3>', re.S)
PRICE_RE = re.compile(r'<h2 class="text-primary">(.*?)</h2>', re.S)
LISTED_RE = re.compile(r'Listed:\s*([^<]+)<', re.S)
BUY_RE = re.compile(r'action="([^"]*?/secondhand/buy/([^/"]+)/?)"', re.S)


def clean(s):
    return html.unescape(re.sub(r"\s+", " ", s)).strip()


def parse_listings(page):
    """Return (status, listings). status in {'ok', 'empty', 'inactive', 'unknown'}."""
    listings = []
    for m in PANEL_RE.finditer(page):
        block = m.group(1)
        buy = BUY_RE.search(block)
        if not buy:
            continue
        title = TITLE_RE.search(block)
        price = PRICE_RE.search(block)
        listed = LISTED_RE.search(block)
        listings.append({
            "id": buy.group(2),
            "type": clean(title.group(1)) if title else "?",
            "price": clean(price.group(1)) if price else "?",
            "listed": clean(listed.group(1)) if listed else "?",
            "buy_url": html.unescape(buy.group(1)),
        })
    if listings:
        return "ok", listings
    if INACTIVE_RE.search(page):
        return "inactive", []
    if NO_TICKETS_RE.search(page):
        return "empty", []
    # Fallback: page has buy links we couldn't fit into a panel → still count them
    ids = set(BUY_RE.findall(page))
    if ids:
        return "ok", [{"id": i, "type": "?", "price": "?", "listed": "?", "buy_url": u} for u, i in ids]
    return "unknown", []


# --------------------------------------------------------------------------- #
# Notifiers
# --------------------------------------------------------------------------- #

def log(msg):
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


class Notifier:
    def __init__(self, args):
        self.a = args

    def send(self, title, body, url=None, priority="high"):
        sent, failed, configured = [], [], 0
        for fn in (self._ntfy, self._telegram, self._pushover, self._email,
                   self._desktop, self._exec, self._bell):
            name = fn.__name__.lstrip("_")
            try:
                if fn(title, body, url, priority):
                    configured += 1
                    sent.append(name)
            except urllib.error.HTTPError as e:  # never let a notifier crash the watcher
                configured += 1
                detail = e.read().decode("utf-8", "replace")[:300]
                failed.append(name)
                log(f"notifier '{name}' FAILED: HTTP {e.code} {e.reason} – {detail}")
            except Exception as e:
                configured += 1
                failed.append(name)
                log(f"notifier '{name}' FAILED: {type(e).__name__}: {e}")
        if configured == 0:
            log("WARNING: no notification channel configured (e.g. --ntfy, --telegram-token/--telegram-chat, "
                "--desktop) – you will only see alerts in this terminal!")
            return False
        if sent:
            log(f"notification sent via: {', '.join(sent)}")
        return not failed

    # -- ntfy.sh (or self-hosted ntfy) ------------------------------------- #
    def _ntfy(self, title, body, url, priority):
        if not self.a.ntfy:
            return False
        topic = self.a.ntfy.strip()
        if topic.startswith("http"):
            server, _, topic = topic.rstrip("/").rpartition("/")
        else:
            server = self.a.ntfy_server.rstrip("/")
        # JSON publish API: safe for emoji/UTF-8 (HTTP headers are latin-1 only)
        payload = {
            "topic": topic,
            "title": title,
            "message": body,
            "priority": 5 if priority == "high" else 3,
            "tags": ["ticket", "rotating_light"] if priority == "high" else ["information_source"],
        }
        if url:
            payload["click"] = url
            payload["actions"] = [{"action": "view", "label": "Open marketplace", "url": url}]
        headers = {"Content-Type": "application/json"}
        if self.a.ntfy_token:
            headers["Authorization"] = f"Bearer {self.a.ntfy_token}"
        req = urllib.request.Request(server, data=json.dumps(payload).encode("utf-8"),
                                     headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=15) as r:
            resp = json.loads(r.read().decode("utf-8", "replace"))
        if "id" not in resp:
            raise RuntimeError(f"unexpected ntfy response: {resp}")
        return True

    # -- Telegram ----------------------------------------------------------- #
    def _telegram(self, title, body, url, priority):
        if not (self.a.telegram_token and self.a.telegram_chat):
            return False
        text = f"*{title}*\n{body}"
        if url:
            text += f"\n{url}"
        data = urllib.parse.urlencode({
            "chat_id": self.a.telegram_chat,
            "text": text,
            "parse_mode": "Markdown",
            "disable_web_page_preview": "true",
        }).encode()
        urllib.request.urlopen(
            f"https://api.telegram.org/bot{self.a.telegram_token}/sendMessage", data=data, timeout=15
        ).read()
        return True

    # -- Pushover ----------------------------------------------------------- #
    def _pushover(self, title, body, url, priority):
        if not (self.a.pushover_token and self.a.pushover_user):
            return False
        data = {
            "token": self.a.pushover_token, "user": self.a.pushover_user,
            "title": title, "message": body,
            "priority": "1" if priority == "high" else "0",
        }
        if url:
            data["url"] = url
            data["url_title"] = "Open marketplace"
        urllib.request.urlopen(
            "https://api.pushover.net/1/messages.json", data=urllib.parse.urlencode(data).encode(), timeout=15
        ).read()
        return True

    # -- E-mail via SMTP ---------------------------------------------------- #
    def _email(self, title, body, url, priority):
        if not (self.a.email_to and self.a.smtp_host):
            return False
        msg = EmailMessage()
        msg["Subject"] = title
        msg["From"] = self.a.smtp_from or self.a.smtp_user or self.a.email_to
        msg["To"] = self.a.email_to
        msg.set_content(body + (f"\n\n{url}" if url else ""))
        with smtplib.SMTP(self.a.smtp_host, self.a.smtp_port, timeout=20) as s:
            s.starttls()
            if self.a.smtp_user:
                s.login(self.a.smtp_user, self.a.smtp_pass or "")
            s.send_message(msg)
        return True

    # -- Desktop notification (Linux / macOS / Windows) --------------------- #
    def _desktop(self, title, body, url, priority):
        if not self.a.desktop:
            return False
        if sys.platform == "darwin":
            script = f'display notification {json.dumps(body)} with title {json.dumps(title)} sound name "Glass"'
            subprocess.run(["osascript", "-e", script], check=False, timeout=10)
            if url and priority == "high":
                subprocess.run(["open", url], check=False, timeout=10)
        elif sys.platform.startswith("win"):
            ps = (
                "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null;"
                "$x=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent('ToastText02');"
                f"$x.GetElementsByTagName('text')[0].AppendChild($x.CreateTextNode({json.dumps(title)}))|Out-Null;"
                f"$x.GetElementsByTagName('text')[1].AppendChild($x.CreateTextNode({json.dumps(body)}))|Out-Null;"
                "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('secondhand-watcher').Show($x)"
            )
            subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=False, timeout=15)
            if url and priority == "high":
                os.startfile(url)  # type: ignore[attr-defined]
        else:
            subprocess.run(["notify-send", "-u", "critical" if priority == "high" else "normal",
                            title, body], check=False, timeout=10)
            if url and priority == "high":
                subprocess.run(["xdg-open", url], check=False, timeout=10,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True

    # -- Arbitrary command (e.g. a shell script) ---------------------------- #
    def _exec(self, title, body, url, priority):
        if not self.a.exec:
            return False
        env = dict(os.environ, NOTIFY_TITLE=title, NOTIFY_BODY=body, NOTIFY_URL=url or "")
        subprocess.run(self.a.exec, shell=True, env=env, check=False, timeout=60)
        return True

    # -- Terminal bell ------------------------------------------------------ #
    def _bell(self, title, body, url, priority):
        if not self.a.bell:
            return False
        for _ in range(5 if priority == "high" else 1):
            sys.stdout.write("\a")
            sys.stdout.flush()
            time.sleep(0.3)
        return True


# --------------------------------------------------------------------------- #
# Fetching
# --------------------------------------------------------------------------- #

class Fetcher:
    def __init__(self, url):
        self.url = url
        self.jar = http.cookiejar.CookieJar()  # reuse the session cookie → less load for them
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def get(self):
        req = urllib.request.Request(self.url, headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html",
            "Accept-Language": "en",
            "Cache-Control": "no-cache",
        })
        with self.opener.open(req, timeout=30) as r:
            return r.status, r.read().decode("utf-8", "replace")


# --------------------------------------------------------------------------- #
# State
# --------------------------------------------------------------------------- #

def load_state(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"seen": {}, "last_status": None}


def save_state(path, state):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=2)
    os.replace(tmp, path)


# --------------------------------------------------------------------------- #
# Main loop
# --------------------------------------------------------------------------- #

def format_listings(listings):
    return "\n".join(f"• {l['type']} – {l['price']} (listed {l['listed']})" for l in listings)


def check_once(fetcher, notifier, state, args):
    """Do one check. Returns True on success, False on error (caller backs off)."""
    try:
        status_code, page = fetcher.get()
    except urllib.error.HTTPError as e:
        log(f"HTTP {e.code} from server")
        return False
    except Exception as e:
        log(f"fetch error: {e}")
        return False

    status, listings = parse_listings(page)
    seen = state.setdefault("seen", {})
    now = datetime.now().isoformat(timespec="seconds")

    if status == "unknown":
        log("WARNING: page layout not recognised (no listings, no 'no tickets' message). "
            "Saved to unknown_page.html – the site may have changed.")
        with open("unknown_page.html", "w") as f:
            f.write(page)
        if state.get("last_status") != "unknown":
            notifier.send("Marketplace watcher: unknown page layout",
                          "Could not parse the marketplace page – please check manually.",
                          url=args.url, priority="low")
        state["last_status"] = "unknown"
        return True

    if status == "inactive":
        if state.get("last_status") != "inactive":
            log("Marketplace is currently INACTIVE (closed by organisers). Will keep checking.")
        state["last_status"] = "inactive"
        return True

    if state.get("last_status") == "inactive" and status in ("ok", "empty"):
        log("Marketplace is active again.")
        notifier.send("Marketplace is open again", "The 40C3 ticket marketplace is active again.",
                      url=args.url, priority="low")

    new = [l for l in listings if l["id"] not in seen]
    gone = [i for i in list(seen) if i not in {l["id"] for l in listings}]
    for i in gone:
        del seen[i]  # listing sold/withdrawn; forget so a re-listing notifies again

    if new:
        for l in new:
            seen[l["id"]] = {"first_seen": now, **{k: l[k] for k in ("type", "price", "listed")}}
        n = len(new)
        title = f"🎟 {n} new 40C3 ticket{'s' if n > 1 else ''} on the marketplace!"
        body = format_listings(new) + "\n\nPay within 30 min (card / WERO only)."
        log(title + "\n" + format_listings(new))
        notifier.send(title, body, url=args.url, priority="high")
    else:
        if listings:
            log(f"{len(listings)} listing(s) present, none new.")
        else:
            log("No tickets available.")

    state["last_status"] = status
    return True


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    env = os.environ.get
    p.add_argument("--url", default=env("SH_URL", DEFAULT_URL))
    p.add_argument("--interval", type=float, default=float(env("SH_INTERVAL", DEFAULT_INTERVAL)),
                   help=f"seconds between checks (default {DEFAULT_INTERVAL}, min {MIN_INTERVAL})")
    p.add_argument("--state", default=env("SH_STATE", "secondhand_state.json"), help="state file path")
    p.add_argument("--once", action="store_true", help="check once and exit (for cron)")
    p.add_argument("--test-notify", action="store_true", help="send a test notification and exit")

    g = p.add_argument_group("notifications (combine as many as you like)")
    g.add_argument("--ntfy", default=env("SH_NTFY"), help="ntfy topic name (or full URL)")
    g.add_argument("--ntfy-server", default=env("SH_NTFY_SERVER", "https://ntfy.sh"))
    g.add_argument("--ntfy-token", default=env("SH_NTFY_TOKEN"), help="access token (only for protected topics)")
    g.add_argument("--telegram-token", default=env("SH_TELEGRAM_TOKEN"))
    g.add_argument("--telegram-chat", default=env("SH_TELEGRAM_CHAT"))
    g.add_argument("--pushover-token", default=env("SH_PUSHOVER_TOKEN"))
    g.add_argument("--pushover-user", default=env("SH_PUSHOVER_USER"))
    g.add_argument("--email-to", default=env("SH_EMAIL_TO"))
    g.add_argument("--smtp-host", default=env("SH_SMTP_HOST"))
    g.add_argument("--smtp-port", type=int, default=int(env("SH_SMTP_PORT", "587")))
    g.add_argument("--smtp-user", default=env("SH_SMTP_USER"))
    g.add_argument("--smtp-pass", default=env("SH_SMTP_PASS"))
    g.add_argument("--smtp-from", default=env("SH_SMTP_FROM"))
    g.add_argument("--desktop", action="store_true", default=bool(env("SH_DESKTOP")),
                   help="desktop popup (and open browser on new tickets)")
    g.add_argument("--exec", default=env("SH_EXEC"),
                   help="shell command to run; gets NOTIFY_TITLE/NOTIFY_BODY/NOTIFY_URL env vars")
    g.add_argument("--bell", action="store_true", default=bool(env("SH_BELL")), help="terminal bell")
    args = p.parse_args()

    if args.interval < MIN_INTERVAL:
        log(f"interval {args.interval}s is too aggressive – raising to {MIN_INTERVAL}s (be nice to the site)")
        args.interval = MIN_INTERVAL

    notifier = Notifier(args)

    if args.test_notify:
        # Use the same characters a real alert would use, so the test is meaningful.
        ok = notifier.send("🎟 TEST – 40C3 marketplace watcher",
                           "• Ticket – 190.00 EUR (listed 2026-12-24)\n\nIf you can read this, notifications work. 🎉",
                           url=args.url, priority="high")
        if ok:
            log("TEST OK – check your device. (With ntfy: the topic name in the app must match exactly, "
                "case-sensitive, and the app must be subscribed to the same server.)")
        else:
            log("TEST FAILED – see errors above.")
        sys.exit(0 if ok else 1)

    fetcher = Fetcher(args.url)
    state = load_state(args.state)

    if args.once:
        ok = check_once(fetcher, notifier, state, args)
        save_state(args.state, state)
        sys.exit(0 if ok else 1)

    log(f"Watching {args.url} every ~{args.interval:.0f}s. Ctrl-C to stop.")
    backoff = 0
    while True:
        ok = check_once(fetcher, notifier, state, args)
        save_state(args.state, state)
        if ok:
            backoff = 0
            delay = args.interval * random.uniform(0.85, 1.15)  # jitter
        else:
            backoff = min(backoff + 1, 6)
            delay = min(args.interval * (2 ** backoff), 1800)
            log(f"backing off for {delay:.0f}s")
        try:
            time.sleep(delay)
        except KeyboardInterrupt:
            log("bye")
            break


if __name__ == "__main__":
    main()
