**40C3 Ticket Marketplace Watcher**  
Polls the [40C3 secondhand ticket marketplace  
   
 and notifies you the moment a new ticket is listed.](https://tickets.events.ccc.de/40c3/secondhand/ "https://tickets.events.ccc.de/40c3/secondhand/")  
- Single Python file, **no dependencies** (Python 3.8+)  
- Push notification to your phone via [ntfy, Telegram, Pushover,  
   
 e-mail, desktop popup, terminal bell, or any custom command](https://ntfy.sh "https://ntfy.sh")  
- Notifies **once per new listing** (not every minute while it's still up)  
- Polite by design: \~1 request/minute with jitter, session reuse, backoff on errors  
***Please be gentle.*** *The marketplace page says it will be shut down if the*  
   
 *organisers see irresponsible scraping. The default interval is 60 s and the*  
   
 *script refuses to go below 20 s. A ticket appearing is a human action and you*  
   
 *get a 30-minute payment window anyway — hammering the site gains you nothing*  
   
 *and risks ruining it for everyone.*  
**Prerequisites**  
- Python 3.8 or newer. Check with `python3 --version`  
   
 (on Windows: `python --version`). If missing: `sudo apt install python3`  
   
 (Debian/Ubuntu), `brew install python` (macOS), or  
 [python.org (Windows — tick "Add to PATH").](https://www.python.org/downloads/ "https://www.python.org/downloads/")  
- Nothing else. No `pip install` needed.  
**Quick start (push notification to your phone)**  
1. Install the free **ntfy** app  
   
 ([Android /](https://play.google.com/store/apps/details?id=io.heckel.ntfy "https://play.google.com/store/apps/details?id=io.heckel.ntfy")[iOS) and subscribe to a topic with a hard-to-guess name, e.g. `40c3-tix-k3j4h2g`.  
   
 Anyone who knows the topic name can post to it, so don't use `40c3`.](https://apps.apple.com/app/ntfy/id1625396347 "https://apps.apple.com/app/ntfy/id1625396347")  
2. Test it (should print `TEST OK` and your phone should buzz):  
3.   
```  
python3 watch_secondhand.py --ntfy 40c3-tix-k3j4h2g --test-notify  
   
```  
4. Run it and leave the terminal open:  
5.   
```  
python3 watch_secondhand.py --ntfy 40c3-tix-k3j4h2g  
   
```  
Tapping the notification opens the marketplace. Be quick — you have  
   
 **30 minutes** to pay, card or WERO only.  
**If the test doesn't reach your phone**  
The script prints `TEST OK` when ntfy.sh accepted the message. If you see that  
   
 but nothing arrives on the phone, the problem is on the app side:  
- **Topic name must match exactly** (case-sensitive, no spaces, no typos)  
   
 between the app subscription and `--ntfy`. Pull down to refresh in the app.  
- **Same server**: the app's subscription must be on `ntfy.sh` (the default)  
   
 unless you passed `--ntfy-server`.  
- **Battery optimisation / notification permission** – on Android, exempt the  
   
 ntfy app from battery optimisation and enable "Instant delivery" in its  
   
 settings; on iOS make sure notifications are allowed for ntfy.  
- Confirm the message reached the server with  
 `curl -s "https://ntfy.sh/YOUR-TOPIC/json?poll=1&since=1h"`.  
If you see `notifier 'ntfy' FAILED: ...` instead, that line tells you why  
   
 (network/proxy, invalid topic name, …).  
**Other notification channels (combine freely)**  
  
|  |  |  
| - | - |  
| **Channel** |  **Flags** |  
| ntfy (self-hosted / protected topic) |  `--ntfy <topic> --ntfy-server https://ntfy.example.com --ntfy-token <token>` |  
| Telegram |  `--telegram-token <bot token> --telegram-chat <chat id>` |  
| Pushover |  `--pushover-token <app token> --pushover-user <user key>` |  
| E-mail |  `--email-to you@example.com --smtp-host smtp.example.com --smtp-user … --smtp-pass …` |  
| Desktop popup (+ opens browser) |  `--desktop` (Linux `notify-send`, macOS, Windows) |  
| Terminal bell |  `--bell` |  
| Any command |  `--exec 'your-script.sh'` (gets `$NOTIFY_TITLE`, `$NOTIFY_BODY`, `$NOTIFY_URL`) |  
  
   
Every flag can also be set as an environment variable (`SH_NTFY`,  
   
 `SH_TELEGRAM_TOKEN`, `SH_INTERVAL`, …) — see `python3 watch_secondhand.py --help`.  
**Running it unattended**  
**Option A: systemd user service (Linux, recommended)**  
Keeps running in the background and restarts automatically. The bundled  
   
 `secondhand-watcher.service` expects the files in `~/secondhand-watcher/`, so  
   
 if you put them there the **only thing you need to change is your ntfy topic**.  
```  
# 1. put the files where the service file expects them  
 mkdir -p ~/secondhand-watcher  
 cp watch_secondhand.py secondhand-watcher.service ~/secondhand-watcher/  
   
 # 2. put your ntfy topic into the service file  
 #    (or open it in a text editor and change the Environment=SH_NTFY=... line)  
 sed -i 's/CHANGE-ME-to-your-ntfy-topic/40c3-tix-k3j4h2g/' ~/secondhand-watcher/secondhand-watcher.service  
   
 # 3. install and start the service  
 mkdir -p ~/.config/systemd/user  
 cp ~/secondhand-watcher/secondhand-watcher.service ~/.config/systemd/user/  
 systemctl --user daemon-reload  
 systemctl --user enable --now secondhand-watcher  
   
 # 4. check that it's running – you should see "Watching https://tickets.events.ccc.de/…"  
 journalctl --user -u secondhand-watcher -f        # Ctrl-C to leave the log view  
   
```  
Useful commands afterwards:  
```  
systemctl --user status secondhand-watcher        # is it running?  
 systemctl --user restart secondhand-watcher       # after editing the .service file (run daemon-reload first)  
 systemctl --user disable --now secondhand-watcher # stop it for good  
 loginctl enable-linger $USER                      # keep it running after you log out (servers / always-on laptops)  
   
```  
If you want a different channel than ntfy, replace the `Environment=` line with  
   
 e.g. `Environment=SH_TELEGRAM_TOKEN=… SH_TELEGRAM_CHAT=…` or append the flags  
   
 to `ExecStart=`. If your files live somewhere other than `~/secondhand-watcher`,  
   
 adjust `WorkingDirectory=` and `ExecStart=` accordingly (`%h` means your home directory).  
**Option B: cron (one check per run)**  
```  
* * * * * cd ~/secondhand-watcher && python3 watch_secondhand.py --once --ntfy 40c3-tix-k3j4h2g >> watcher.log 2>&1  
   
```  
**Option C: a terminal window / tmux**  
```  
tmux new -s tix 'python3 watch_secondhand.py --ntfy 40c3-tix-k3j4h2g --bell'  
   
```  
**macOS / Windows**  
Simplest is Option C (leave a terminal open). For always-on use, wrap the  
   
 command in a `launchd` plist (macOS) or Task Scheduler task (Windows) — the  
   
 script has no special requirements.  
**How it works**  
- Fetches the marketplace page every \~60 s (`--interval`, ±15 % jitter),  
   
 reusing the session cookie, with exponential backoff on errors.  
- Parses each listing card (ticket type, price, listed date, and the unique  
   
 ID from its *Buy* link). IDs it has already seen are stored in  
 `secondhand_state.json`, so each listing triggers exactly one notification.  
   
 If a listing disappears and later reappears, you're notified again.  
- Recognises the "No tickets available" and "marketplace is not currently  
   
 active" states; tells you when a closed marketplace reopens.  
- If the page layout changes and can't be parsed, it warns once and saves  
   
 the HTML to `unknown_page.html` so the parser can be fixed.  
**Files**  
  
|  |  |  
| - | - |  
| **File** |  **Purpose** |  
| `watch_secondhand.py` |  the watcher |  
| `secondhand-watcher.service` |  systemd user unit (Option A) |  
| `README.md` |  this file |  
| `.gitignore` |  keeps state files, logs and secrets out of git |  
  
   
Runtime files (not committed): `secondhand_state.json`, `unknown_page.html`, `watcher.log`.  
**Credits**  
The listing HTML structure was verified against sample responses from  
   
 [aberoham/pretix-race (MIT). This  
   
 project deliberately does **not** auto-add tickets to the cart — it just tells you, and you do the clicking.](https://github.com/aberoham/pretix-race "https://github.com/aberoham/pretix-race")  
**License**  
MIT — see `LICENSE`.  
