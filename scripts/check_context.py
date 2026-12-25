"""Opt-in local window and retrieval check using the normal server launcher."""
import argparse
import json
from pathlib import Path
import random
import urllib.request

from piharness import benchmark, config, gguf, models, planning, services


def post(route, **payload):
    request = urllib.request.Request(services.SERVER_URL + route, json.dumps(payload).encode(),
                                     {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=600) as response:
        return json.load(response)


def check(model, window, fill):
    with services.benchmark_server(model, None, window) as (actual, process):
        code = str(random.randrange(100000, 1000000))
        prompt = f"The reference number is {code}. Remember it. "
        if fill:
            target = actual - 384
            ids = post("/tokenize", content=prompt)["tokens"]
            padding = post("/tokenize", content=" Alpha beta gamma delta.")["tokens"]
            ids += (padding * (target // len(padding) + 1))[:target - len(ids)]
            prompt = post("/detokenize", tokens=ids)["content"]
        prompt += "\nWhat is the reference number? Answer only the six digits."
        response = post("/v1/chat/completions", model=models.model_id(model), temperature=0, max_tokens=32,
                        chat_template_kwargs={"enable_thinking": False}, cache_prompt=False,
                        messages=[{"role": "user", "content": prompt}])
        usage = response["usage"]["prompt_tokens"]
        answer = response["choices"][0]["message"]["content"].strip()
        print(json.dumps(dict(window=actual, prompt_tokens=usage, matched=answer == code,
                              runtime=benchmark.runtime_options(process.args), timings=response["timings"])))
        return actual == window and answer == code and (not fill or actual - 512 <= usage < actual)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("--windows", type=int, nargs="+", help="Window sizes in Ki tokens, default to selected profile")
    parser.add_argument("--fill", action="store_true", help="Fill each window almost completely before retrieval")
    args = parser.parse_args()
    model = args.model.resolve()
    if not models.valid_gguf(model, projector=False):
        parser.error("Expected a main GGUF model")
    windows = [n * 1024 for n in args.windows] if args.windows else [planning.planned_context(model, None)]
    limit = gguf._model_context_limit(model)
    maximum = limit[0] if limit else config.MAX_CONTEXT_SIZE
    if any(not 1024 <= n <= maximum for n in windows):
        parser.error("Window outside supported range")
    results = []
    for window in windows:
        try:
            results.append(check(model, window, args.fill))
        except (OSError, RuntimeError, ValueError) as error:
            print(json.dumps(dict(window=window, error=str(error))))
            results.append(False)
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
