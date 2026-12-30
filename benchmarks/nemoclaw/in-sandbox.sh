cd ~/first; export COMPATIBLE_API_KEY=local PATH=$HOME/.local/opt/nemoclaw/current/bin:$PATH
exec nemoclaw osh --state-dir .s -- sandbox exec -n assistant --no-tty -- "$@"
