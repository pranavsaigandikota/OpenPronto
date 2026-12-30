# Goose in a container, for `versus_openclaw.py --app goose`

Goose 1.64.0, with its own defaults and its developer tools (files and shell), and the approval mode that asks nothing, as nobody is there to answer.

    docker build -t goose-bench benchmarks/goose
    docker run -d --name goose-bench goose-bench
    python benchmarks/versus_openclaw.py --app goose --model gemma4:12b first

It reaches Ollama on the PC through `host.docker.internal` and uses the same Gemma 4 12B as the others.
