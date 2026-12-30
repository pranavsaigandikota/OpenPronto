# Hermes Agent in a container, for `versus_openclaw.py --app hermes`

Hermes Agent 1.1.2 (image `nousresearch/hermes-agent:main`, digest `sha256:5a7e0073cf35`, December 2026), set up as its guide for Ollama says.
It refuses models with a window below 64,000 tokens, so it gets a copy of Gemma 4 12B with that window. The weights are the same.

    ollama create gemma4-64k -f benchmarks/hermes/Modelfile
    docker run -d --name hermes-bench --entrypoint sleep nousresearch/hermes-agent:main infinity
    docker cp benchmarks/hermes/config.yaml hermes-bench:/opt/data/config.yaml
    docker exec hermes-bench sh -c "mkdir -p /opt/data/jobs && chown -R hermes /opt/data"
    python benchmarks/versus_openclaw.py --app hermes --model gemma4-64k first

Two things were wrong in our first trial and are not counted against it: Hermes writes only below `/opt/data`, and the files belonged to another user.
