"""BM25 retrieval over earlier feedback. A user's latest note is part of the query."""

import re
from collections import Counter
from math import log, log1p


def tokens(text):
    for word in re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+", text.lower()):
        if word.isascii() or len(word) == 1:
            yield word
        else:
            for i in range(len(word) - 1):
                yield word[i:i + 2]


def rank(notes, query, votes=None, limit=3):
    """Optional votes map each note ID to (positive, negative) counts."""
    if not notes or limit <= 0:
        return []
    votes = votes or {}
    docs = [Counter(tokens(n["text"] + " " + (n.get("tags", "") + " ") * 3)) for n in notes]
    frequencies = Counter(t for doc in docs for t in doc)
    average = sum(doc.total() for doc in docs) / len(docs) or 1
    terms = Counter(tokens(query))
    hits = []
    for note, doc in zip(notes, docs):
        penalty = 1.5 * (0.25 + 0.75 * doc.total() / average)
        score = 0.0
        for term in terms.keys() & doc.keys():
            df = frequencies[term]
            idf = log1p((len(docs) - df + 0.5) / (df + 0.5))
            tf = 2.5 * doc[term] / (doc[term] + penalty)
            score += idf * tf * (1 + log(terms[term]))
        if score:
            up, down = votes.get(note["id"], (0, 0))
            # With no explicit votes, the multiplier is 1.
            weight = 0.5 + (up + 1) / (up + down + 2)
            hits.append((score * weight, note))
    hits.sort(key=lambda hit: (-round(hit[0], 8), hit[1]["id"]))
    return [note for _, note in hits[:limit]]


def recall(packet):
    notes = packet.get("feedback", [])
    if len(notes) < 2:
        return []
    query = notes[-1]["text"] + "\n" + packet["history"][-1]["text"]
    return rank(notes[:-1], query)

