#!/bin/bash
# Prepares the Owner's home machine (Ubuntu 24.04 under WSL2 as the distribution
# aiql-paper, which the dev Agent's guard keeps it out of, or plain Ubuntu) as
# the Paper host (workspace/plans/2026-12-03-home-host-migration.md).
# Run as root from a checkout of this repository, one step at a time:
#
#   setup-home-host.sh base     WSL isolation, packages, Docker, build container, users, entry, deploy key
#   setup-home-host.sh clone    /opt/ai-quant-lab over the read-only deploy key
#   setup-home-host.sh runner   GitHub Actions runner as aiql-runner (label aiql-home); asks for the token
#   setup-home-host.sh backup   daily copy of /srv/aiql and /var/lib/aiql-host
#   setup-home-host.sh check    what is in place
#
# It never reads, writes or prints a trading secret: the Owner puts the Shioaji
# and FinMind files into /etc/aiql/secrets by hand, and installs Paper itself
# with "從零安裝" in docs/operations/paper-host.md. The runner registration
# token is copied by the Owner from Settings → Actions → Runners and typed at
# the prompt; it is never an argument.
set -euo pipefail
umask 022
test "$(id -u)" = 0 || { echo "run as root (sudo)" >&2; exit 2; }
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
repo_url=git@github.com:hauwei1108/ai-quant-lab.git
runner_home=/opt/actions-runner
# github.com's published ed25519 host key, served on ssh.github.com:443 too. Git goes
# over port 443 because networks such as the Owner's office block port 22.
github_host_key="[ssh.github.com]:443 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"

wsl() { grep -qi microsoft /proc/sys/kernel/osrelease 2>/dev/null; }

step_base() {
  if wsl; then
    # The Linux side must not reach the Owner's Windows account: no Windows drives
    # (they are open to every Linux user and act as the Owner) and no running of
    # Windows programs. systemd runs the services.
    # Its default user (what plain `wsl` and \\wsl.localhost\aiql-paper act as) is the
    # Owner's own Linux user, never root and never in the docker group.
    owner=${SUDO_USER:-}
    { test -n "$owner" && test "$owner" != root && id "$owner" >/dev/null 2>&1; } || { echo "run base with sudo from the Owner's own Linux user" >&2; exit 2; }
    ! id -nG "$owner" | tr ' ' '\n' | grep -qx docker || { echo "$owner is in the docker group (root-equivalent); remove it: gpasswd -d $owner docker" >&2; exit 2; }
    wanted=$'[boot]\nsystemd=true\n\n[automount]\nenabled=false\nmountFsTab=false\n\n[interop]\nenabled=false\nappendWindowsPath=false\n\n[user]\ndefault='"$owner"$'\n'
    if test "$(cat /etc/wsl.conf 2>/dev/null)" != "${wanted%$'\n'}"; then
      printf '%s' "$wanted" > /etc/wsl.conf
      echo "wrote /etc/wsl.conf: run 'wsl --shutdown' in Windows, reopen Ubuntu, then run base again" >&2
      exit 3
    fi
    test "$(ps -p 1 -o comm=)" = systemd || { echo "systemd is not running" >&2; exit 1; }
    ! test -d /mnt/c/Windows || { echo "/mnt/c is still mounted" >&2; exit 1; }
  fi
  timedatectl set-timezone Asia/Taipei
  apt-get update -q
  DEBIAN_FRONTEND=noninteractive apt-get install -y -q docker.io docker-buildx git python3-venv jq curl sqlite3 unattended-upgrades
  systemctl enable --now docker
  # Builds run in their own BuildKit container capped at a third of memory (at most
  # 4 GiB), so a build that runs out of memory dies inside that cap instead of the
  # kernel choosing a bot or the market service (aiql-agent-deploy build-release).
  memory_mib=$(( $(awk '/MemTotal/ {print $2}' /proc/meminfo) / 1024 / 3 ))
  test "$memory_mib" -le 4096 || memory_mib=4096
  # BuildKit runs privileged, so its image is pinned (v0.35.1, 2026-11-19).
  docker buildx inspect aiql-build >/dev/null 2>&1 || docker buildx create --name aiql-build --driver docker-container \
    --driver-opt image=moby/buildkit:v0.35.1@sha256:baf6138eb8c37644800c7c913fba051e840ebb9ba13eaf92d92ef9a1712d0b4c \
    --driver-opt "memory=${memory_mib}m" --driver-opt "memory-swap=${memory_mib}m" --driver-opt cpu-shares=256 >/dev/null
  docker buildx inspect --bootstrap aiql-build >/dev/null
  # Security updates still install, but nothing is restarted behind the bots' back
  # (2026-11-26 an update restarted the market service on the AWS host).
  install -d /etc/needrestart/conf.d
  printf '%s\n' "\$nrconf{restart} = 'l';" > /etc/needrestart/conf.d/90-aiql.conf
  id aiql-runner >/dev/null 2>&1 || useradd --system --create-home --home-dir /var/lib/aiql-runner --shell /bin/bash aiql-runner
  install -d -m 0755 /srv/aiql
  install -d -m 0700 /etc/aiql/secrets
  install -d -m 0700 /srv/aiql-backup
  install -m 0755 "$here/aiql-agent-host-command" /usr/local/bin/aiql-agent-host-command
  install -m 0755 "$here/aiql-runner-job-check.sh" /usr/local/sbin/aiql-runner-job-check.sh
  printf '%s\n' 'Defaults:aiql-runner env_reset' 'aiql-runner ALL=(root) NOPASSWD: /usr/local/bin/aiql-agent-host-command' > /etc/sudoers.d/aiql-runner.tmp
  visudo -cf /etc/sudoers.d/aiql-runner.tmp >/dev/null
  chmod 0440 /etc/sudoers.d/aiql-runner.tmp
  mv /etc/sudoers.d/aiql-runner.tmp /etc/sudoers.d/aiql-runner
  install -d -m 0700 /root/.ssh
  test -f /root/.ssh/aiql_deploy || ssh-keygen -q -t ed25519 -N '' -C aiql-home-host -f /root/.ssh/aiql_deploy
  grep -qxF "$github_host_key" /root/.ssh/known_hosts 2>/dev/null || echo "$github_host_key" >> /root/.ssh/known_hosts
  printf 'Host github.com\n  HostName ssh.github.com\n  Port 443\n  IdentityFile /root/.ssh/aiql_deploy\n  IdentitiesOnly yes\n' > /root/.ssh/config
  echo "Add this as a read-only deploy key (Settings → Deploy keys):"
  cat /root/.ssh/aiql_deploy.pub
}

step_clone() {
  if test -d /opt/ai-quant-lab/.git; then git -C /opt/ai-quant-lab fetch --quiet origin main; else git clone --quiet "$repo_url" /opt/ai-quant-lab; fi
  git -C /opt/ai-quant-lab log -1 --format='%H %cd' origin/main
}

step_runner() {
  test -x /usr/local/sbin/aiql-runner-job-check.sh || { echo "run base first" >&2; exit 1; }
  read -rsp "runner registration token: " token; echo
  [[ "$token" =~ ^[A-Za-z0-9]{20,64}$ ]] || { echo "token looks wrong" >&2; exit 2; }
  release=$(curl -fsS https://api.github.com/repos/actions/runner/releases/latest)
  version=$(jq -r .tag_name <<< "$release"); version=${version#v}
  [[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "runner version unknown" >&2; exit 1; }
  file="actions-runner-linux-x64-$version.tar.gz"
  # The release notes publish each archive's SHA-256 between markers:
  # <!-- BEGIN SHA linux-x64 -->…<!-- END SHA linux-x64 -->.
  expected=$(jq -r .body <<< "$release" | grep -oE 'BEGIN SHA linux-x64 -->[0-9a-f]{64}' | grep -oE '[0-9a-f]{64}$' | head -n 1 || true)
  [[ "$expected" =~ ^[0-9a-f]{64}$ ]] || { echo "runner checksum not published" >&2; exit 1; }
  # Root only ever runs scripts from a freshly unpacked, verified copy: an older
  # runner directory (writable by aiql-runner) is removed, never reused.
  for unit in /etc/systemd/system/actions.runner.*.service; do
    test -e "$unit" || continue
    systemctl disable --now "$(basename "$unit")" || true
    rm -rf -- "$unit" "$unit.d"
  done
  # The runner unit stops only its main process; whatever an older job left goes too.
  pkill -KILL -u aiql-runner || true
  rm -rf -- "$runner_home"
  staging=$(mktemp -d)
  curl -fsSL -o "$staging/$file" "https://github.com/actions/runner/releases/download/v$version/$file"
  test "$(sha256sum "$staging/$file" | cut -d' ' -f1)" = "$expected" || { rm -rf -- "$staging"; echo "runner checksum mismatch" >&2; exit 1; }
  install -d -m 0755 "$runner_home"
  tar -xzf "$staging/$file" -C "$runner_home" --no-same-owner
  rm -rf -- "$staging"
  "$runner_home/bin/installdependencies.sh" >/dev/null
  install -d -o aiql-runner -g aiql-runner "$runner_home/_diag" "$runner_home/_work"
  chown aiql-runner:aiql-runner "$runner_home"
  # The token reaches config.sh through the environment only: never in any argv.
  (
    export ACTIONS_RUNNER_INPUT_TOKEN="$token"
    cd "$runner_home" && runuser -u aiql-runner -- ./config.sh --unattended \
      --url https://github.com/hauwei1108/ai-quant-lab --name "$(hostname)-aiql-home" --labels aiql-home --no-default-labels --replace
  )
  unset token
  # Root runs svc.sh while the unpacked files are still root's, then hands the tree over
  # (the runner updates itself in place).
  (cd "$runner_home" && ./svc.sh install aiql-runner >/dev/null)
  chown -R aiql-runner:aiql-runner "$runner_home"
  unit=$(cat "$runner_home/.service")
  [[ "$unit" =~ ^actions\.runner\.[A-Za-z0-9._-]+\.service$ ]] || { echo "runner unit unknown" >&2; exit 1; }
  # The job check sits in a root-owned drop-in, out of the runner's reach.
  install -d -m 0755 "/etc/systemd/system/$unit.d"
  printf '[Service]\nEnvironment=ACTIONS_RUNNER_HOOK_JOB_STARTED=/usr/local/sbin/aiql-runner-job-check.sh\n' > "/etc/systemd/system/$unit.d/aiql.conf"
  systemctl daemon-reload
  systemctl enable --now "$unit"
  echo "runner $unit active; the runner updates itself, so keep this machine online"
}

step_backup() {
  cat > /usr/local/sbin/aiql-home-backup <<'SCRIPT'
#!/bin/bash
# Copies /srv/aiql and /var/lib/aiql-host (never /etc/aiql/secrets) to
# /srv/aiql-backup/<date>, keeping 7 days. Every SQLite database (found by its
# header, whatever its name) is copied with the online backup API so a copy taken
# while Paper writes is consistent; everything else, chain marks included, goes
# into one archive. Any failure fails the unit.
set -euo pipefail
roots=(/srv/aiql /var/lib/aiql-host)
day=$(date +%Y-%m-%d)
out=/srv/aiql-backup/$day
need_kib=$(( $(du -sk "${roots[@]}" | awk '{s+=$1} END {print s}') + 1048576 ))
free_kib=$(df -Pk /srv/aiql-backup | awk 'NR==2 {print $4}')
test "$free_kib" -ge "$need_kib" || { echo "aiql-home-backup: ${free_kib} KiB free, need ${need_kib}" >&2; exit 1; }
rm -rf -- "$out.partial"
install -d -m 0700 "$out.partial"
files=$out.partial/files.list
: > "$files"
find "${roots[@]}" -type f ! -name '*-wal' ! -name '*-shm' ! -name '*-journal' -print0 |
  while IFS= read -r -d '' path; do
    if test "$(head -c 15 "$path" 2>/dev/null)" = "SQLite format 3"; then
      target="$out.partial/sqlite$path"
      install -d -m 0700 "$(dirname "$target")"
      nice -n 19 sqlite3 "file:$path?mode=ro" ".backup '$target'"
    else
      printf '%s\0' "$path" >> "$files"
    fi
  done
# Files that change or go away while the night session writes are expected (tar exit 1).
status=0
nice -n 19 ionice -c 3 tar --null -T "$files" --ignore-failed-read --warning=no-file-changed --warning=no-file-removed \
  -czf "$out.partial/files.tar.gz" || status=$?
test "$status" -le 1 || exit "$status"
rm -f -- "$files"
rm -rf -- "$out"
mv "$out.partial" "$out"
ls -1d /srv/aiql-backup/????-??-?? | head -n -7 | xargs -r rm -rf --
SCRIPT
  chmod 0755 /usr/local/sbin/aiql-home-backup
  # A failed copy leaves a line in the host's alert journal, as the watchdog does.
  printf '[Unit]\nDescription=Alert: daily copy of the Paper host state failed\n[Service]\nType=oneshot\nExecStart=/usr/bin/systemd-cat -t aiql-alert -p err /bin/echo aiql-home-backup failed\n' > /etc/systemd/system/aiql-home-backup-failed.service
  printf '[Unit]\nDescription=Daily copy of the Paper host state\nOnFailure=aiql-home-backup-failed.service\n[Service]\nType=oneshot\nNice=19\nIOSchedulingClass=idle\nExecStart=/usr/local/sbin/aiql-home-backup\n' > /etc/systemd/system/aiql-home-backup.service
  printf '[Unit]\nDescription=Daily copy of the Paper host state at 02:00 Taipei\n[Timer]\nOnCalendar=*-*-* 02:00:00 Asia/Taipei\nPersistent=true\n[Install]\nWantedBy=timers.target\n' > /etc/systemd/system/aiql-home-backup.timer
  systemctl daemon-reload
  systemctl enable --now aiql-home-backup.timer
}

step_check() {
  echo "wsl_isolated: $(if ! wsl; then echo not_wsl; elif test -d /mnt/c/Windows; then echo no; else echo yes; fi)"
  echo "timezone: $(timedatectl show -p Timezone --value)"
  echo "docker: $(docker version --format '{{.Server.Version}}' 2>/dev/null || echo missing)"
  echo "build_container: $(docker buildx inspect aiql-build >/dev/null 2>&1 && echo present || echo missing)"
  echo "memory_kib: $(awk '/MemTotal/ {print $2}' /proc/meminfo)"
  echo "disk_free_kib: $(df -Pk /srv/aiql | awk 'NR==2 {print $4}')"
  echo "entry: $(test -x /usr/local/bin/aiql-agent-host-command && echo present || echo missing)"
  echo "job_check: $(grep -ls aiql-runner-job-check.sh /etc/systemd/system/actions.runner.*.service.d/aiql.conf >/dev/null && echo present || echo missing)"
  echo "sudoers: $(test -f /etc/sudoers.d/aiql-runner && echo present || echo missing)"
  echo "repo: $(git -C /opt/ai-quant-lab rev-parse --short origin/main 2>/dev/null || echo missing)"
  echo "runner: $(systemctl is-active "$(cat "$runner_home/.service" 2>/dev/null || echo none)" 2>/dev/null || echo missing)"
  echo "backup_timer: $(systemctl is-enabled aiql-home-backup.timer 2>/dev/null || echo missing)"
  echo "secrets: $(find /etc/aiql/secrets -maxdepth 1 -type f 2>/dev/null | wc -l) files (contents not read)"
  echo "egress_country: $(curl -fsS https://ipinfo.io/country 2>/dev/null || echo unknown)"
}

case "${1:-}" in
  base) step_base ;;
  clone) step_clone ;;
  runner) step_runner ;;
  backup) step_backup ;;
  check) step_check ;;
  *) sed -n '5,10p' "$0" >&2; exit 2 ;;
esac
