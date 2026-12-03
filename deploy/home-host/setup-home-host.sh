#!/bin/bash
# Prepares the Owner's home machine (Ubuntu 24.04 under WSL2, or plain Ubuntu)
# as the Paper host (workspace/plans/2026-12-03-home-host-migration.md).
# Run as root from a checkout of this repository, one step at a time:
#
#   setup-home-host.sh base            packages, Docker, users, directories, deploy key
#   setup-home-host.sh clone           /opt/ai-quant-lab over the read-only deploy key
#   setup-home-host.sh runner <token>  GitHub Actions runner as aiql-runner (label aiql-home)
#   setup-home-host.sh backup          daily copy of /srv/aiql and /var/lib/aiql-host
#   setup-home-host.sh check           what is in place
#
# It never reads, writes or prints a secret: the Owner puts the Shioaji and
# FinMind files into /etc/aiql/secrets by hand, and installs Paper itself with
# "從零安裝" in docs/operations/paper-host.md. The runner token is a one-hour
# registration token from the repository's Settings → Actions → Runners page.
set -euo pipefail
umask 022
test "$(id -u)" = 0 || { echo "run as root (sudo)" >&2; exit 2; }
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
repo_url=git@github.com:hauwei1108/ai-quant-lab.git
runner_home=/opt/actions-runner
# github.com's published ed25519 host key.
github_host_key="github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"

step_base() {
  if grep -qi microsoft /proc/sys/kernel/osrelease 2>/dev/null; then
    test "$(ps -p 1 -o comm=)" = systemd || { echo "WSL is not running systemd: add [boot] systemd=true to /etc/wsl.conf, then wsl --shutdown" >&2; exit 1; }
  fi
  timedatectl set-timezone Asia/Taipei
  apt-get update -q
  DEBIAN_FRONTEND=noninteractive apt-get install -y -q docker.io docker-buildx git python3-venv jq curl sqlite3 unattended-upgrades
  systemctl enable --now docker
  # Security updates still install, but nothing is restarted behind the bots' back
  # (2026-11-26 an update restarted the market service on the AWS host).
  install -d /etc/needrestart/conf.d
  printf '%s\n' "\$nrconf{restart} = 'l';" > /etc/needrestart/conf.d/90-aiql.conf
  id aiql-runner >/dev/null 2>&1 || useradd --system --create-home --home-dir /var/lib/aiql-runner --shell /bin/bash aiql-runner
  install -d -m 0755 /srv/aiql
  install -d -m 0700 /etc/aiql/secrets
  install -d -m 0700 /srv/aiql-backup
  install -m 0755 "$here/aiql-agent-host-command" /usr/local/bin/aiql-agent-host-command
  printf '%s\n' 'Defaults:aiql-runner env_reset' 'aiql-runner ALL=(root) NOPASSWD: /usr/local/bin/aiql-agent-host-command' > /etc/sudoers.d/aiql-runner.tmp
  visudo -cf /etc/sudoers.d/aiql-runner.tmp >/dev/null
  chmod 0440 /etc/sudoers.d/aiql-runner.tmp
  mv /etc/sudoers.d/aiql-runner.tmp /etc/sudoers.d/aiql-runner
  install -d -m 0700 /root/.ssh
  test -f /root/.ssh/aiql_deploy || ssh-keygen -q -t ed25519 -N '' -C aiql-home-host -f /root/.ssh/aiql_deploy
  grep -qxF "$github_host_key" /root/.ssh/known_hosts 2>/dev/null || echo "$github_host_key" >> /root/.ssh/known_hosts
  grep -q '^Host github.com$' /root/.ssh/config 2>/dev/null || printf 'Host github.com\n  IdentityFile /root/.ssh/aiql_deploy\n  IdentitiesOnly yes\n' >> /root/.ssh/config
  echo "Add this as a read-only deploy key (Settings → Deploy keys):"
  cat /root/.ssh/aiql_deploy.pub
}

step_clone() {
  if test -d /opt/ai-quant-lab/.git; then git -C /opt/ai-quant-lab fetch --quiet origin main; else git clone --quiet "$repo_url" /opt/ai-quant-lab; fi
  git -C /opt/ai-quant-lab log -1 --format='%H %cd' origin/main
}

step_runner() {
  token=${1:?runner registration token}
  [[ "$token" =~ ^[A-Za-z0-9]{20,64}$ ]] || { echo "token looks wrong" >&2; exit 2; }
  release=$(curl -fsS https://api.github.com/repos/actions/runner/releases/latest)
  version=$(jq -r .tag_name <<< "$release"); version=${version#v}
  [[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "runner version unknown" >&2; exit 1; }
  file="actions-runner-linux-x64-$version.tar.gz"
  # The release notes publish each archive's SHA-256 next to its name.
  expected=$(jq -r .body <<< "$release" | grep -oE "$file[^0-9a-f]*[0-9a-f]{64}" | grep -oE '[0-9a-f]{64}$' | head -n 1)
  [[ "$expected" =~ ^[0-9a-f]{64}$ ]] || { echo "runner checksum not published" >&2; exit 1; }
  install -d -o aiql-runner -g aiql-runner "$runner_home"
  curl -fsSL -o "$runner_home/$file" "https://github.com/actions/runner/releases/download/v$version/$file"
  test "$(sha256sum "$runner_home/$file" | cut -d' ' -f1)" = "$expected" || { rm -f "$runner_home/$file"; echo "runner checksum mismatch" >&2; exit 1; }
  runuser -u aiql-runner -- tar -xzf "$runner_home/$file" -C "$runner_home"
  rm -f "$runner_home/$file"
  "$runner_home/bin/installdependencies.sh" >/dev/null
  runuser -u aiql-runner -- "$runner_home/config.sh" --unattended --url https://github.com/hauwei1108/ai-quant-lab \
    --token "$token" --name "$(hostname)-aiql-home" --labels aiql-home --no-default-labels --replace --disableupdate
  (cd "$runner_home" && ./svc.sh install aiql-runner && ./svc.sh start)
}

step_backup() {
  cat > /usr/local/sbin/aiql-home-backup <<'SCRIPT'
#!/bin/bash
# Copies /srv/aiql and /var/lib/aiql-host (never /etc/aiql/secrets) to
# /srv/aiql-backup/<date>, keeping 7 days. SQLite files are copied with the
# online backup API so a copy taken while Paper writes is still consistent.
set -euo pipefail
day=$(date +%Y-%m-%d)
out=/srv/aiql-backup/$day
rm -rf -- "$out.partial"
install -d -m 0700 "$out.partial"
nice -n 19 ionice -c 3 tar --exclude='*.db' --exclude='*.db-wal' --exclude='*.db-shm' --exclude='*.sqlite*' \
  -czf "$out.partial/files.tar.gz" /srv/aiql /var/lib/aiql-host 2>/dev/null || true
find /srv/aiql /var/lib/aiql-host \( -name '*.db' -o -name '*.sqlite' \) -type f -print0 2>/dev/null |
  while IFS= read -r -d '' db; do
    target="$out.partial/sqlite$db"
    install -d -m 0700 "$(dirname "$target")"
    nice -n 19 sqlite3 "file:$db?mode=ro" ".backup '$target'"
  done
rm -rf -- "$out"
mv "$out.partial" "$out"
ls -1d /srv/aiql-backup/????-??-?? | head -n -7 | xargs -r rm -rf --
SCRIPT
  chmod 0755 /usr/local/sbin/aiql-home-backup
  printf '[Unit]\nDescription=Daily copy of the Paper host state\n[Service]\nType=oneshot\nExecStart=/usr/local/sbin/aiql-home-backup\n' > /etc/systemd/system/aiql-home-backup.service
  printf '[Unit]\nDescription=Daily copy of the Paper host state at 02:00 Taipei\n[Timer]\nOnCalendar=*-*-* 02:00:00 Asia/Taipei\nPersistent=true\n[Install]\nWantedBy=timers.target\n' > /etc/systemd/system/aiql-home-backup.timer
  systemctl daemon-reload
  systemctl enable --now aiql-home-backup.timer
}

step_check() {
  echo "timezone: $(timedatectl show -p Timezone --value)"
  echo "docker: $(docker version --format '{{.Server.Version}}' 2>/dev/null || echo missing)"
  echo "buildx: $(docker buildx version 2>/dev/null | head -n 1 || echo missing)"
  echo "memory_kib: $(awk '/MemTotal/ {print $2}' /proc/meminfo)"
  echo "disk_free_kib: $(df -Pk /srv/aiql | awk 'NR==2 {print $4}')"
  echo "entry: $(test -x /usr/local/bin/aiql-agent-host-command && echo present || echo missing)"
  echo "sudoers: $(test -f /etc/sudoers.d/aiql-runner && echo present || echo missing)"
  echo "repo: $(git -C /opt/ai-quant-lab rev-parse --short origin/main 2>/dev/null || echo missing)"
  echo "runner: $(systemctl is-active 'actions.runner.*' 2>/dev/null | head -n 1 || echo missing)"
  echo "backup_timer: $(systemctl is-enabled aiql-home-backup.timer 2>/dev/null || echo missing)"
  echo "secrets: $(ls /etc/aiql/secrets 2>/dev/null | wc -l) files (names and contents not read)"
  echo "egress_country: $(curl -fsS https://ipinfo.io/country 2>/dev/null || echo unknown)"
}

case "${1:-}" in
  base) step_base ;;
  clone) step_clone ;;
  runner) shift; step_runner "$@" ;;
  backup) step_backup ;;
  check) step_check ;;
  *) sed -n '5,10p' "$0" >&2; exit 2 ;;
esac
