# NemoClaw in containers, for `versus_openclaw.py --app nemoclaw`

NemoClaw 0.1.2 deploys OpenClaw (2026.11.13 in the image that `deployment.yaml` names) into an OpenShell sandbox. Its README says that the Windows installer
does not reach a first reply on local Docker, so it runs on Linux here: Docker in a container (`nemo-bench`), and beside it Ubuntu 24.04 (`nemo-cli`) with the NemoClaw command.

    docker run -d --privileged --name nemo-bench -v nemo-run:/var/run -v nemo-home:/home/me -v nemo-lib:/var/lib/docker docker:28-dind
    docker run -d --name nemo-cli --network container:nemo-bench -v nemo-run:/var/run -v nemo-home:/home/me ubuntu:24.04 sleep infinity

Install NemoClaw in `nemo-cli` as its guide says, put `deployment.yaml` into `/home/me/first` and apply it there, and put `in-sandbox.sh` into `/home/me`.
`192.168.65.254` is how Docker Desktop's containers reach this PC, where Ollama runs.

The jobs run with `openclaw agent --local` inside the sandbox. For that, OpenClaw gets its own settings file, `/sandbox/bench/openclaw.json`: the model `openai/gemma4:12b`
at Ollama's `/v1` address, the key from `BENCH_KEY`, and `/sandbox/workspace` as its folder. The other settings are those of the deployment.

    python benchmarks/versus_openclaw.py --app nemoclaw --model gemma4:12b first

NemoClaw's sandbox works at the level of the Linux kernel and covers the whole agent. Pronto's covers only the code that the model writes. That difference is not part of this test.
