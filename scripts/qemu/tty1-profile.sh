# Source at the end of the normal user's Bash login profile, never system-wide.
if shopt -q login_shell && [[ $- == *i* && -z ${SSH_CONNECTION:-}${SSH_CLIENT:-}${SSH_TTY:-} &&
      -t 0 && -t 1 && -f "$HOME/.config/genesis/autostart-tty1" &&
      $(tty) == /dev/tty1 && -x "$HOME/.local/bin/genesis" ]]; then
  # No exec: exit, cancellation or an error returns to the login shell.
  GENESIS_OAUTH_HEADLESS=1 "$HOME/.local/bin/genesis" ||
    printf '%s\n' 'Genesis stopped with an error; Bash is still available.' >&2
fi
