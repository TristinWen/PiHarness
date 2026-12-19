"""Optional offline word2vec text embeddings for hybrid retrieval."""
from functools import lru_cache
from math import isfinite
from heapq import nlargest


@lru_cache(maxsize=1)
def load(path, mtime):
    import numpy as np
    with path.open(encoding="utf8") as stream:
        rows, dims = map(int, next(stream).split())
        if not (1 <= dims <= 2048 and 1 <= rows <= 500000 and rows * dims <= 64000000):
            raise ValueError("Provide a smaller word2vec text file")
        matrix = np.zeros((rows, dims), dtype="float32")
        lookup = {}
        for i, line in enumerate(stream):
            token, raw = line.split(maxsplit=1)
            vector = np.fromstring(raw, dtype="float32", sep=" ")
            norm = np.linalg.norm(vector)
            if len(vector) == dims and norm > 0 and isfinite(norm):
                matrix[i] = vector / norm
                lookup[token.casefold()] = i
    return lookup, matrix


def nearest(path, words):
    lookup, matrix = load(path, path.stat().st_mtime_ns)
    ids = [lookup[word] for word in words if word in lookup]
    if not ids:
        return {}
    scores = matrix @ matrix[ids].mean(axis=0)
    return dict(nlargest(12, ((word, float(scores[i])) for word, i in lookup.items()
                              if scores[i] >= .55 and word not in words and word.isalnum()),
                         key=lambda item: item[1]))
