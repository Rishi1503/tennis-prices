#!/usr/bin/env bash
# The collector on the server (a systemd timer, :10 and :40; see nba-props/infra/server).
# The Mac's run-collect.sh is zsh with Homebrew paths and caffeinate; this is the same job for
# Linux, with the server's two modes (~/.config/bots/mode):
#
#   live   exactly what the Mac did: pull, collect, commit data and state, push.
#   trial  the server runs beside the Mac, which is still the collector of record. It must not
#          push, and it must not spend TheRundown's free budget a second time. So it collects
#          in a second clone (~/tennis-prices-trial) that never pulls or pushes, with no
#          TheRundown key, and its PropLine snapshots go to this clone's data/propline (the
#          trial clone's data/propline is a link to it). The pricing job reads this clone,
#          which gets Kalshi and TheRundown snapshots by `git pull` from what the Mac and
#          GitHub push: the same public files the Mac prices from, plus the server's own
#          PropLine snapshots, which are the ones a sleeping Mac loses.
# PropLine snapshots never enter git in either mode (.gitignore: data/propline/).
set -u
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"
MAIN="$HOME/tennis-prices"; TRIAL="$HOME/tennis-prices-trial"
LOG="$HOME/logs/tennis-collect.log"; mkdir -p "$HOME/logs"
exec >>"$LOG" 2>&1
MODE="$(cat "$HOME/.config/bots/mode" 2>/dev/null || echo trial)"
key() { cat "$HOME/.config/tennis-prices/$1" 2>/dev/null; }
export PROPLINE_API_KEY="$(key propline_key)"
echo "=== collect ($MODE) $(date '+%Y-%m-%d %H:%M %Z') ==="
if [ "$MODE" = live ]; then
  cd "$MAIN" || exit 1
  export THERUNDOWN_API_KEY="$(key therundown_key)"
  git pull -q --no-rebase -X theirs --no-edit
  timeout 600 uv run --no-project --python 3.12 python collect.py
  git add data state
  if ! git diff --cached --quiet; then
    git -c user.name="price-collector" -c user.email="price-collector@users.noreply.github.com" \
      commit -q -m "snapshot from the server $(date -u +%Y-%m-%dT%H:%MZ)"
    git pull -q --no-rebase -X theirs --no-edit && git push -q && echo "pushed"
  fi
else
  cd "$TRIAL" || { echo "no trial clone at $TRIAL"; exit 1; }
  mkdir -p "$MAIN/data/propline"
  [ -e data/propline ] || ln -s "$MAIN/data/propline" data/propline
  # this clone never pulls (its state files differ on purpose), so take the collector's code
  # alone from GitHub: a fix pushed from the Mac reaches the trial too
  git fetch -q origin master && git checkout -q origin/master -- collect.py || echo "collector code not refreshed"
  unset THERUNDOWN_API_KEY
  timeout 600 uv run --no-project --python 3.12 python collect.py
fi
echo "=== done ==="
