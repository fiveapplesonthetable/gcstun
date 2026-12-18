#!/bin/bash
# Emails when the RU<->VM AmneziaWG link goes down (xray on the RU box then
# falls back to the paid GCS route) and again when it recovers.
# Runs every 2 minutes; alerts after 3 consecutive failed checks.
set -u
STATE=/home/zim/vpn-watch/state
RU=176.113.82.126
SEND=/home/zim/.claude/skills/send-email/send_email.py
FAILS_TO_ALERT=3

[ -f "$STATE" ] && read -r status fails since < "$STATE" || { status=up; fails=0; since=$(date +%s); }

if ping -c3 -W3 -q 10.68.0.1 >/dev/null 2>&1; then ok=1; else ok=0; fi

mail() {
  python3 "$SEND" --subject "$1" --body-file <(printf '%s\n' "$2") >/dev/null 2>&1
}

now=$(date +%s)
if [ $ok = 1 ]; then
  if [ "$status" = down ]; then
    mins=$(( (now - since) / 60 ))
    mail "[vpn/russia] Amnezia back up (was down ${mins} min)" \
"The direct AmneziaWG link to Russia is working again at $(date -u '+%F %T') UTC.
It was down for about ${mins} minutes. New connections are back on the free route."
  fi
  echo "up 0 $now" > "$STATE"
  exit 0
fi

fails=$((fails + 1))
if [ "$status" = up ] && [ $fails -ge $FAILS_TO_ALERT ]; then
  if timeout 6 bash -c "</dev/tcp/$RU/443" 2>/dev/null; then
    mail "[vpn/russia] Switched to backup (Google Cloud)" \
"The AmneziaWG link from home to Russia has been down for ~$((fails * 2)) minutes (since about $(date -u -d @$((now - fails*120)) '+%F %T') UTC).
The Russian server itself is reachable, so the phone VPN keeps working over the backup Google Cloud route: slower to start each page, costs ~£0.10/GB.
It switches back on its own when Amnezia recovers; you will get another email then.
If this persists for hours, Russia may have started blocking AmneziaWG too."
  else
    mail "[vpn/russia] Russian server unreachable from home" \
"Since about $(date -u -d @$((now - fails*120)) '+%F %T') UTC neither the AmneziaWG link nor the Russian server (176.113.82.126:443, the encrypted entry) is reachable from the home VM.
Either the Russian server is down or home internet is down. The phone VPN is probably not working at all right now."
  fi
  echo "down $fails $((now - fails*120))" > "$STATE"
  exit 0
fi
if [ "$status" = down ]; then echo "down $fails $since" > "$STATE"; else echo "up $fails $since" > "$STATE"; fi
